"""Shared agent result construction."""

from __future__ import annotations

from datetime import datetime

from procureguard.config import Settings, get_settings
from procureguard.observability.telemetry import deterministic_telemetry, model_telemetry
from procureguard.schemas.common import AgentName, ValidationOutcome, utc_now
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.agent_runtime import finalize_result
from procureguard.services.outcome import AgentOutcome


def result_from_outcome(
    *,
    request: AgentRequest,
    agent_name: AgentName,
    agent_version: str,
    outcome: AgentOutcome,
    started_at: datetime,
    completed_at: datetime,
    settings: Settings | None = None,
) -> AgentResult:
    """Build an :class:`AgentResult` from a deterministic service outcome."""
    resolved_settings = settings or get_settings()
    latency_ms = max((completed_at - started_at).total_seconds() * 1000.0, 0.0)
    model_result = outcome.model_result
    if isinstance(model_result, dict) and outcome.model_calls > 0:
        failed = bool(outcome.model_failed) or bool(model_result.get("error"))
        succeeded = bool(outcome.model_succeeded)
        if not outcome.model_attempted and outcome.model_calls > 0:
            # backward-safe fallback
            succeeded = not failed
        attempted = bool(outcome.model_attempted) or outcome.model_calls > 0
        telemetry = model_telemetry(
            model=str(model_result.get("model") or resolved_settings.gemini_model),
            prompt_version=str(model_result.get("prompt_version") or "unknown"),
            latency_ms=round(latency_ms, 3),
            input_tokens=model_result.get("input_tokens"),
            output_tokens=model_result.get("output_tokens"),
            input_cost_per_million_usd=resolved_settings.gemini_input_cost_per_million_usd,
            output_cost_per_million_usd=resolved_settings.gemini_output_cost_per_million_usd,
            validation_outcome=ValidationOutcome.FAILED if failed else ValidationOutcome.PASSED,
            model_calls=outcome.model_calls,
            model_attempted=attempted,
            model_succeeded=bool(succeeded),
            model_failed=bool(failed),
            notes=(
                f"Model request attempted but failed safely: {model_result.get('error')}"
                if failed
                else "Gemini structured extraction; token usage reported by provider only."
            ),
        )
    else:
        telemetry = deterministic_telemetry(latency_ms=round(latency_ms, 3))

    return finalize_result(
        request=request,
        agent_name=agent_name,
        agent_version=agent_version,
        status=outcome.status,
        summary=outcome.summary,
        started_at=started_at,
        completed_at=completed_at or utc_now(),
        telemetry=telemetry,
        findings=outcome.findings,
        escalations=outcome.escalations,
        contradictions=outcome.contradictions,
        confidence=outcome.confidence,
        payload=outcome.payload,
    )
