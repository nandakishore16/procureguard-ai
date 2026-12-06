"""Optional Langfuse observability (config-gated, safe fallback).

Exports safe metadata only (IDs, statuses, latency, model/tokens/cost counts).
No document contents or secrets are exported. If Langfuse is unavailable or the
SDK API differs, local telemetry/persistence remains the source of truth.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import Any

from procureguard.config import Settings
from procureguard.schemas.envelope import AgentResult

logger = logging.getLogger(__name__)


class LangfuseObserver:
    """Small safe wrapper around Langfuse SDK v5."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.enabled = settings.langfuse_configured
        self._client: Any | None = None
        self._init_error: str | None = None
        self._disabled_reason: str | None = None
        if self.enabled:
            try:
                from langfuse import Langfuse

                self._client = Langfuse(
                    public_key=settings.langfuse_public_key,
                    secret_key=(
                        settings.langfuse_secret_key.get_secret_value()
                        if settings.langfuse_secret_key
                        else None
                    ),
                    host=settings.langfuse_host,
                )
            except Exception as exc:  # pragma: no cover
                self.enabled = False
                self._init_error = type(exc).__name__
                self._disabled_reason = f"init_failed:{self._init_error}"

    @property
    def status(self) -> str:
        if self._client is not None and self.enabled:
            return "configured"
        if self.settings.langfuse_enabled and not self.settings.langfuse_configured:
            return "enabled_but_not_configured"
        if self._disabled_reason:
            return self._disabled_reason
        return "disabled"

    def flush(self) -> None:
        if self._client is not None:
            import contextlib

            with contextlib.suppress(Exception):  # pragma: no cover
                self._client.flush()

    @contextmanager
    def assessment_trace(
        self,
        *,
        run_id: str,
        pack_id: str | None,
        synthetic: bool | None,
        parameters: dict[str, Any],
    ) -> Iterator[dict[str, Any]]:
        """Yield a context dict; never raises."""
        ctx: dict[str, Any] = {"root": None, "trace_id": None}
        if not self.enabled or self._client is None:
            yield ctx
            return
        safe_params = {
            k: v
            for k, v in parameters.items()
            if k in {"use_model", "include_product_discovery", "category", "max_price"}
        }
        try:
            trace_id = None
            try:
                trace_id = self._client.create_trace_id(seed=run_id)
            except Exception:
                trace_id = None
            ctx["trace_id"] = trace_id
            root = self._client.start_observation(
                name="procureguard.assessment",
                as_type="span",
                trace_context={"trace_id": trace_id} if trace_id else None,
                input={
                    "run_id": run_id,
                    "pack_id": pack_id,
                    "synthetic": synthetic,
                    "parameters": safe_params,
                },
                metadata={"synthetic": synthetic, "read_only": True, "run_id": run_id},
            )
            ctx["root"] = root
        except Exception as exc:  # pragma: no cover
            self.enabled = False
            self._disabled_reason = f"runtime_disabled:{type(exc).__name__}"
            logger.warning("Langfuse tracing disabled: %s", self._disabled_reason)
            yield ctx
            return
        try:
            yield ctx
        finally:
            try:
                root = ctx.get("root")
                if root is not None:
                    root.end()
            except Exception:
                pass

    def finalize_trace(self, ctx: dict[str, Any], result: AgentResult) -> None:
        root = ctx.get("root") if ctx else None
        if root is None:
            return
        with suppress(Exception):
            root.update(
                output={
                    "status": result.status.value,
                    "recommendation": (result.payload.get("governance") or {}).get(
                        "recommendation"
                    ),
                    "recommended_supplier_id": (result.payload.get("governance") or {}).get(
                        "recommended_supplier_id"
                    ),
                    "finding_count": len(result.findings),
                    "escalation_count": len(result.escalations),
                },
                metadata={
                    "latency_ms": result.telemetry.latency_ms,
                    "model_calls": result.telemetry.model_calls,
                    "synthetic": result.synthetic,
                },
            )

    def record_agent_result(self, ctx: dict[str, Any], result: AgentResult) -> None:
        root = ctx.get("root") if ctx else None
        if root is None or self._client is None:
            return
        trace_id = ctx.get("trace_id")
        try:
            span = self._client.start_observation(
                name=f"agent.{result.agent_name.value}",
                as_type="span",
                trace_context={"trace_id": trace_id} if trace_id else None,
                input={"agent_name": result.agent_name.value, "run_id": result.run_id},
                metadata={
                    "latency_ms": result.telemetry.latency_ms,
                    "model_calls": result.telemetry.model_calls,
                    "validation_outcome": result.telemetry.validation_outcome.value,
                },
            )
            span.update(
                output={
                    "status": result.status.value,
                    "summary": result.summary[:500],
                    "findings": len(result.findings),
                    "escalations": len(result.escalations),
                    "contradictions": len(result.contradictions),
                }
            )
            if result.telemetry.model_calls > 0:
                gen = self._client.start_observation(
                    name=f"gemini.{result.agent_name.value}",
                    as_type="generation",
                    trace_context={"trace_id": trace_id} if trace_id else None,
                    model=result.telemetry.model,
                    input={"prompt_version": result.telemetry.prompt_version},
                    output={"status": result.status.value},
                    usage_details=(
                        {
                            "input": result.telemetry.input_tokens,
                            "output": result.telemetry.output_tokens,
                        }
                        if result.telemetry.input_tokens is not None
                        or result.telemetry.output_tokens is not None
                        else None
                    ),
                    metadata={
                        "latency_ms": result.telemetry.latency_ms,
                        "estimated_cost_usd": (
                            str(result.telemetry.estimated_cost_usd)
                            if result.telemetry.estimated_cost_usd is not None
                            else None
                        ),
                    },
                )
                with suppress(Exception):
                    gen.end()
            span.end()
        except Exception:
            pass


def get_observer(settings: Settings) -> LangfuseObserver:
    return LangfuseObserver(settings)
