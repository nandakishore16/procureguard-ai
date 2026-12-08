"""FastMCP server exposing every specialist agent and the full assessment.

Each tool is independently discoverable and invocable. Tools are read-only: they
return validated analysis envelopes and never place orders, contact vendors, or
perform any real procurement transaction.

Transport is stdio by default, which is what MCP clients such as Claude Desktop or
the Amber-style client examples use. Streamable HTTP is available through the module
CLI when an HTTP client needs it.
"""

from __future__ import annotations

import argparse
import json
import re
from decimal import Decimal
from typing import Any, NoReturn

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import ValidationError

from procureguard.config import Settings, get_settings
from procureguard.core.errors import (
    AgentInputError,
    ErrorCode,
    ProcureGuardError,
)
from procureguard.persistence.repository import (
    ProcurementRepository,
    SqliteProcurementRepository,
)
from procureguard.schemas.common import SCHEMA_VERSION, AgentName
from procureguard.schemas.envelope import AgentResult, ErrorEnvelope
from procureguard.schemas.procurement import ProcurementDocument, ProcurementPackInput
from procureguard.services.invocation import invoke_agent, new_run_id, resolve_pack
from procureguard.services.workflow import run_workflow

_SERVER_INSTRUCTIONS = (
    "ProcureGuard AI exposes read-only construction procurement analysis. Every tool "
    "returns validated JSON with status, findings, evidence references, confidence, "
    "escalations, and telemetry. All tools are analysis-only decision support: they "
    "never award contracts, approve payments, contact vendors, or place purchase orders. "
    "Bundled datasets are synthetic and labeled as such."
)


def _error_payload(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, ProcureGuardError):
        envelope = ErrorEnvelope(
            error_code=exc.code,
            message=exc.message,
            details=exc.details,
        )
    elif isinstance(exc, ValidationError):
        envelope = ErrorEnvelope(
            error_code=ErrorCode.VALIDATION_ERROR,
            message="Input failed schema validation.",
            details={
                "errors": [
                    {
                        "loc": [str(part) for part in error.get("loc", ())],
                        "msg": str(error.get("msg", "invalid value")),
                        "type": str(error.get("type", "validation_error")),
                    }
                    for error in exc.errors(include_url=False)
                ]
            },
        )
    else:
        envelope = ErrorEnvelope(
            error_code=ErrorCode.INTERNAL_ERROR,
            message="The tool failed safely. No sensitive details are exposed.",
        )
    return envelope.model_dump(mode="json")


def _fail(exc: Exception) -> NoReturn:
    """Raise a protocol-level tool error carrying a safe structured envelope."""
    raise ToolError(json.dumps(_error_payload(exc), ensure_ascii=False))


def _result_envelope(tool: str, result: AgentResult, *, persisted: bool) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": tool,
        "read_only": True,
        "persisted": persisted,
        "result": result.model_dump(mode="json"),
    }


def _resolve_run_id(run_id: str | None) -> str:
    """Validate a caller-supplied run ID and generate one when omitted.

    Run IDs are used in logs, persisted rows, and evidence correlation, so they are
    restricted to a safe, length-bounded character set. Invalid identifiers raise a
    structured ``validation_error`` instead of being silently accepted.
    """
    if run_id is None:
        return new_run_id()
    if not isinstance(run_id, str):
        raise AgentInputError(
            "run_id must be a string",
            code=ErrorCode.VALIDATION_ERROR,
            details={"field": "run_id", "expected": "string"},
        )
    candidate = run_id.strip()
    if not candidate:
        return new_run_id()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", candidate):
        raise AgentInputError(
            "run_id must be 1-128 characters using letters, digits, '.', '_', ':' or '-'.",
            code=ErrorCode.VALIDATION_ERROR,
            details={"field": "run_id"},
        )
    return candidate


_PARAMETER_KEYS = frozenset(
    {
        "use_model",
        "include_product_discovery",
        "product_discovery",
        "category",
        "required_attributes",
        "optional_attributes",
        "max_price",
    }
)
_BOOLEAN_PARAMETERS = frozenset({"use_model", "include_product_discovery"})
_MAPPING_PARAMETERS = frozenset({"product_discovery", "required_attributes", "optional_attributes"})


def _invalid_parameters(message: str, field: str) -> AgentInputError:
    return AgentInputError(
        message,
        code=ErrorCode.VALIDATION_ERROR,
        details={"field": f"parameters.{field}"},
    )


def _validate_parameters(parameters: dict[str, Any] | None) -> dict[str, Any]:
    """Validate optional MCP tool parameters with structured errors.

    Unknown or mistyped controls are rejected rather than silently ignored so a
    caller cannot believe a requested option took effect when it did not.
    """
    if parameters is None:
        return {}
    if not isinstance(parameters, dict):
        raise AgentInputError(
            "parameters must be a JSON object",
            code=ErrorCode.VALIDATION_ERROR,
            details={"field": "parameters", "expected": "object"},
        )
    validated: dict[str, Any] = {}
    for key, value in parameters.items():
        if not isinstance(key, str) or not key.strip():
            raise _invalid_parameters("parameter names must be non-empty strings", "key")
        name = key.strip()
        if name not in _PARAMETER_KEYS:
            raise _invalid_parameters(
                f"unsupported parameter {name!r}; allowed: {', '.join(sorted(_PARAMETER_KEYS))}",
                name,
            )
        if name in _BOOLEAN_PARAMETERS:
            if not isinstance(value, bool):
                raise _invalid_parameters(f"{name!r} must be a boolean", name)
        elif name in _MAPPING_PARAMETERS:
            if not isinstance(value, dict):
                raise _invalid_parameters(f"{name!r} must be an object", name)
        elif name == "category" and not isinstance(value, str):
            raise _invalid_parameters("'category' must be a string", name)
        elif name == "max_price" and (
            isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal))
        ):
            raise _invalid_parameters("'max_price' must be a string or number", name)
        validated[name] = value
    return validated


def _validate_governance_dependencies(
    agent_name: AgentName, specialist_results: list[AgentResult] | None
) -> list[AgentResult]:
    if specialist_results is None:
        return []
    if agent_name != AgentName.GOVERNANCE:
        raise AgentInputError(
            "specialist_results are only accepted by the governance review tool",
            code=ErrorCode.AGENT_INPUT_INVALID,
        )
    return list(specialist_results)


def create_mcp_server(
    *,
    settings: Settings | None = None,
    repository: ProcurementRepository | None = None,
    name: str = "ProcureGuard AI",
) -> FastMCP:
    """Build a FastMCP server with all seven procurement tools.

    Args:
        settings: Optional settings override; defaults to process settings.
        repository: Optional persistence repository. When omitted, a SQLite
            repository is created from ``DATABASE_URL``/``SQLITE_PATH``.
        name: Server name shown to MCP clients.

    Returns:
        A configured :class:`fastmcp.FastMCP` instance.
    """
    resolved = settings or get_settings()
    resolved_repository = repository or SqliteProcurementRepository.from_url(
        resolved.resolved_database_url,
        busy_timeout_ms=resolved.database_busy_timeout_ms,
    )
    server = FastMCP(
        name,
        instructions=_SERVER_INSTRUCTIONS,
        mask_error_details=False,
    )

    def _invoke(
        *,
        tool_name: str,
        agent_name: AgentName,
        pack: ProcurementPackInput | None,
        dataset_id: str,
        documents: list[ProcurementDocument] | None = None,
        run_id: str | None = None,
        parameters: dict[str, Any] | None,
        specialist_results: list[AgentResult] | None = None,
        use_model: bool | None = None,
    ) -> dict[str, Any]:
        try:
            params = _validate_parameters(parameters)
            if use_model is not None:
                params["use_model"] = use_model
            resolved_pack = resolve_pack(
                pack,
                dataset_id=dataset_id,
                documents=documents,
                settings=resolved,
                use_model=params.get("use_model", False),
            )
            resolved_run_id = _resolve_run_id(run_id)
            dependencies = _validate_governance_dependencies(agent_name, specialist_results)
            result = invoke_agent(
                agent_name,
                pack=resolved_pack,
                settings=resolved,
                run_id=resolved_run_id,
                parameters=params,
                specialist_results=dependencies,
                repository=resolved_repository,
            )
            return _result_envelope(tool_name, result, persisted=True)
        except Exception as exc:
            _fail(exc)

    @server.tool
    def parse_procurement_documents(
        pack: ProcurementPackInput | None = None,
        documents: list[ProcurementDocument] | None = None,
        dataset_id: str = "dc-electrical-01",
        run_id: str | None = None,
        parameters: dict[str, Any] | None = None,
        use_model: bool | None = None,
    ) -> dict[str, Any]:
        """Extract document facts with page/table/row evidence.

        Provide either an inline ``pack`` or a bundled synthetic ``dataset_id``. Facts
        are only accepted when their quote exists in supplied page text. Set
        ``use_model`` only when a Gemini credential is configured; otherwise the
        deterministic extractor runs.
        """
        return _invoke(
            tool_name="parse_procurement_documents",
            agent_name=AgentName.DOCUMENT_INTELLIGENCE,
            pack=pack,
            dataset_id=dataset_id,
            documents=documents,
            run_id=run_id,
            parameters=parameters,
            use_model=use_model,
        )

    @server.tool
    def level_supplier_bids(
        pack: ProcurementPackInput | None = None,
        documents: list[ProcurementDocument] | None = None,
        dataset_id: str = "dc-electrical-01",
        run_id: str | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Normalize bids, compute Decimal landed totals, and rank eligible bidders.

        Missing prices, incompatible units, currency mismatches, and ambiguous scope
        produce explicit escalations rather than guessed values.
        """
        return _invoke(
            tool_name="level_supplier_bids",
            agent_name=AgentName.BID_LEVELING,
            pack=pack,
            dataset_id=dataset_id,
            documents=documents,
            run_id=run_id,
            parameters=parameters,
        )

    @server.tool
    def check_spec_compliance(
        pack: ProcurementPackInput | None = None,
        documents: list[ProcurementDocument] | None = None,
        dataset_id: str = "dc-electrical-01",
        run_id: str | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compare submittals with specification requirements.

        Results distinguish compliant, non-compliant, missing, and unverifiable
        requirements. Missing responses are never treated as compliant.
        """
        return _invoke(
            tool_name="check_spec_compliance",
            agent_name=AgentName.COMPLIANCE,
            pack=pack,
            dataset_id=dataset_id,
            documents=documents,
            run_id=run_id,
            parameters=parameters,
        )

    @server.tool
    def assess_delivery_risk(
        pack: ProcurementPackInput | None = None,
        documents: list[ProcurementDocument] | None = None,
        dataset_id: str = "dc-electrical-01",
        run_id: str | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Validate the schedule graph and compute deterministic delivery exposure.

        Missing dates, impossible sequences, and unsupported lead-time claims are
        escalated with the information a human must supply.
        """
        return _invoke(
            tool_name="assess_delivery_risk",
            agent_name=AgentName.SCHEDULE_RISK,
            pack=pack,
            dataset_id=dataset_id,
            documents=documents,
            run_id=run_id,
            parameters=parameters,
        )

    @server.tool
    def discover_product_alternatives(
        pack: ProcurementPackInput | None = None,
        documents: list[ProcurementDocument] | None = None,
        dataset_id: str = "dc-electrical-01",
        run_id: str | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Search a supplied catalog only for matching product alternatives.

        Pass ``category``, ``required_attributes``, or ``max_price`` via
        ``parameters``. Nothing is invented: no match yields an explicit reason.
        """
        return _invoke(
            tool_name="discover_product_alternatives",
            agent_name=AgentName.PRODUCT_DISCOVERY,
            pack=pack,
            dataset_id=dataset_id,
            documents=documents,
            run_id=run_id,
            parameters=parameters,
        )

    @server.tool
    def review_procurement_decision(
        pack: ProcurementPackInput | None = None,
        documents: list[ProcurementDocument] | None = None,
        dataset_id: str = "dc-electrical-01",
        run_id: str | None = None,
        parameters: dict[str, Any] | None = None,
        specialist_results: list[AgentResult] | None = None,
    ) -> dict[str, Any]:
        """Aggregate specialist evidence into a governance recommendation.

        When ``specialist_results`` are omitted, the bid leveling, compliance, and
        schedule agents run first. The result is always advisory and requires a human
        reviewer; critical evidence gaps block approval.
        """
        return _invoke(
            tool_name="review_procurement_decision",
            agent_name=AgentName.GOVERNANCE,
            pack=pack,
            dataset_id=dataset_id,
            documents=documents,
            run_id=run_id,
            parameters=parameters,
            specialist_results=specialist_results,
        )

    @server.tool
    def run_procurement_assessment(
        pack: ProcurementPackInput | None = None,
        documents: list[ProcurementDocument] | None = None,
        dataset_id: str = "dc-electrical-01",
        run_id: str | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run the complete LangGraph assessment and persist the run.

        The graph sequences document extraction, bid leveling, compliance, schedule
        risk, optional product discovery, and governance. It routes invalid inputs or
        specialist failures to a human escalation instead of fabricating a result.
        """
        try:
            params = _validate_parameters(parameters)
            resolved_pack = resolve_pack(
                pack,
                dataset_id=dataset_id,
                documents=documents,
                settings=resolved,
                use_model=params.get("use_model", False),
            )
            resolved_run_id = _resolve_run_id(run_id)
            result = run_workflow(
                resolved_pack,
                run_id=resolved_run_id,
                parameters=params,
                settings=resolved,
                repository=resolved_repository,
            )
            return _result_envelope("run_procurement_assessment", result, persisted=True)
        except Exception as exc:
            _fail(exc)

    return server


def main(argv: list[str] | None = None) -> None:
    """Run the MCP server over stdio (default) or Streamable HTTP."""
    parser = argparse.ArgumentParser(description="ProcureGuard AI MCP server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)

    server = create_mcp_server()
    if args.transport == "stdio":
        server.run(transport="stdio", show_banner=False)
    else:
        server.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            show_banner=False,
        )


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    main()
