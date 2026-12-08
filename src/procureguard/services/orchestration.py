"""LangGraph orchestration for the read-only procurement assessment workflow.

The graph owns sequencing, conditional routing, shared state, and persistence. Each
specialist remains independently callable and contains no dependency on this module.
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from procureguard.agents.bid_leveling.agent import run as run_bid_leveling
from procureguard.agents.compliance.agent import run as run_compliance
from procureguard.agents.document_intelligence.agent import run as run_document_intelligence
from procureguard.agents.governance.agent import run as run_governance
from procureguard.agents.product_discovery.agent import run as run_product_discovery
from procureguard.agents.schedule_risk.agent import run as run_schedule_risk
from procureguard.config import Settings, get_settings
from procureguard.core.errors import ProcureGuardError
from procureguard.observability.langfuse import get_observer
from procureguard.observability.telemetry import deterministic_telemetry
from procureguard.persistence.repository import ProcurementRepository
from procureguard.schemas.agents import (
    BidLevelingPayload,
    CompliancePayload,
    DocumentIntelligencePayload,
    GovernancePayload,
    ProductDiscoveryPayload,
    RecommendationStatus,
    ScheduleRiskPayload,
    WorkflowError,
    WorkflowPayload,
)
from procureguard.schemas.common import (
    AgentName,
    AgentStatus,
    ValidationOutcome,
    utc_now,
)
from procureguard.schemas.confidence import Confidence
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.schemas.findings import Contradiction, Escalation, EscalationCode, Finding
from procureguard.schemas.procurement import ProcurementPack
from procureguard.schemas.telemetry import Telemetry
from procureguard.services.agent_runtime import build_request, finalize_result
from procureguard.services.confidence import make_escalation
from procureguard.services.mitigations import build_mitigations
from procureguard.services.pack_builder import extraction_issues

_STATE_ORDER: dict[AgentStatus, int] = {
    AgentStatus.OK: 0,
    AgentStatus.INSUFFICIENT_EVIDENCE: 1,
    AgentStatus.ESCALATED: 2,
    AgentStatus.ERROR: 3,
}


class ProcurementWorkflowState(TypedDict, total=False):
    """Typed shared state for the procurement assessment graph."""

    run_id: str
    request_metadata: dict[str, Any]
    pack: ProcurementPack
    evidence_ids: list[str]
    parameters: dict[str, Any]
    product_discovery_parameters: dict[str, Any]
    include_product_discovery: bool
    document_intelligence: AgentResult | None
    bid_leveling: AgentResult | None
    compliance: AgentResult | None
    schedule_risk: AgentResult | None
    product_discovery: AgentResult | None
    governance: AgentResult | None
    specialist_results: list[AgentResult]
    findings: list[Finding]
    escalations: list[Escalation]
    contradictions: list[Contradiction]
    confidence: Confidence | None
    telemetry: Telemetry | None
    final_recommendation: str | None
    workflow_status: AgentStatus
    errors: list[dict[str, Any]]
    input_issues: list[str]
    result: AgentResult | None


def _worst_status(statuses: list[AgentStatus]) -> AgentStatus:
    return max(statuses, key=lambda status: _STATE_ORDER[status]) if statuses else AgentStatus.OK


def _safe_error(agent_name: str, exc: Exception) -> dict[str, Any]:
    if isinstance(exc, ProcureGuardError):
        return {"error_code": exc.code.value, "message": exc.message, "agent_name": agent_name}
    if isinstance(exc, ValidationError):
        return {
            "error_code": "validation_error",
            "message": "Specialist input or output failed schema validation.",
            "agent_name": agent_name,
        }
    # Do not leak provider/SDK internals; keep message actionable and safe.
    name = type(exc).__name__
    return {
        "error_code": "internal_error",
        "message": f"Specialist execution failed safely ({name}). Check logs/configuration.",
        "agent_name": agent_name,
    }


def _specialist_request(
    *,
    agent_name: AgentName,
    pack: ProcurementPack,
    run_id: str,
    parameters: dict[str, Any],
) -> AgentRequest:
    return build_request(
        agent_name=agent_name,
        pack=pack,
        run_id=run_id,
        parameters=parameters,
    )


def _should_include_product_discovery(
    pack: ProcurementPack, parameters: dict[str, Any]
) -> tuple[bool, dict[str, Any]]:
    query = parameters.get("product_discovery")
    discovery_parameters: dict[str, Any] = dict(query) if isinstance(query, dict) else {}
    for key in ("category", "required_attributes", "optional_attributes", "max_price"):
        if key in parameters and key not in discovery_parameters:
            discovery_parameters[key] = parameters[key]
    requested = bool(parameters.get("include_product_discovery")) or bool(
        discovery_parameters.get("category")
        or discovery_parameters.get("required_attributes")
        or discovery_parameters.get("optional_attributes")
        or discovery_parameters.get("max_price") is not None
    )
    return pack.catalog is not None and requested, discovery_parameters


def build_procurement_graph(
    *,
    settings: Settings | None = None,
    repository: ProcurementRepository | None = None,
) -> Any:
    """Build and compile the LangGraph assessment graph."""
    resolved_settings = settings or get_settings()

    def validate_input(state: ProcurementWorkflowState) -> dict[str, Any]:
        pack = state["pack"]
        issues: list[str] = []
        issues.extend(issue.message for issue in extraction_issues(pack) if issue.blocking)
        if not pack.evidence:
            issues.append("The pack has no normalized evidence records.")
        if not pack.quotations:
            issues.append("The pack has no supplier quotations to level.")
        include_discovery, discovery_parameters = _should_include_product_discovery(
            pack, state.get("parameters", {})
        )
        return {
            "evidence_ids": [record.evidence_id for record in pack.evidence],
            "input_issues": issues,
            "workflow_status": (AgentStatus.INSUFFICIENT_EVIDENCE if issues else AgentStatus.OK),
            "include_product_discovery": include_discovery,
            "product_discovery_parameters": discovery_parameters,
            "errors": [],
            "specialist_results": [],
        }

    def _run_specialist(
        state: ProcurementWorkflowState,
        *,
        field: str,
        agent_name: AgentName,
        runner: Any,
    ) -> dict[str, Any]:
        pack = state["pack"]
        try:
            request = _specialist_request(
                agent_name=agent_name,
                pack=pack,
                run_id=state["run_id"],
                parameters=state.get("parameters", {}),
            )
            if agent_name == AgentName.DOCUMENT_INTELLIGENCE:
                result = runner(
                    request,
                    use_model=(
                        state.get("parameters", {}).get("use_model") is True
                        and state["pack"].metadata.get("source_mode") != "uploaded_documents"
                    ),
                    settings=resolved_settings,
                )
            elif agent_name == AgentName.PRODUCT_DISCOVERY:
                result = runner(
                    request.model_copy(
                        update={
                            "parameters": state.get("product_discovery_parameters", {}),
                        }
                    ),
                    settings=resolved_settings,
                )
            else:
                result = runner(request, settings=resolved_settings)
            if repository is not None:
                repository.save_agent_result(result)
            return {
                field: result,
                "workflow_status": result.status,
            }
        except Exception as exc:
            error = _safe_error(agent_name.value, exc)
            return {
                field: None,
                "workflow_status": AgentStatus.ERROR,
                "errors": [*state.get("errors", []), error],
            }

    def document_intelligence_node(state: ProcurementWorkflowState) -> dict[str, Any]:
        return _run_specialist(
            state,
            field="document_intelligence",
            agent_name=AgentName.DOCUMENT_INTELLIGENCE,
            runner=run_document_intelligence,
        )

    def bid_leveling_node(state: ProcurementWorkflowState) -> dict[str, Any]:
        return _run_specialist(
            state,
            field="bid_leveling",
            agent_name=AgentName.BID_LEVELING,
            runner=run_bid_leveling,
        )

    def compliance_node(state: ProcurementWorkflowState) -> dict[str, Any]:
        return _run_specialist(
            state,
            field="compliance",
            agent_name=AgentName.COMPLIANCE,
            runner=run_compliance,
        )

    def schedule_risk_node(state: ProcurementWorkflowState) -> dict[str, Any]:
        return _run_specialist(
            state,
            field="schedule_risk",
            agent_name=AgentName.SCHEDULE_RISK,
            runner=run_schedule_risk,
        )

    def product_discovery_node(state: ProcurementWorkflowState) -> dict[str, Any]:
        return _run_specialist(
            state,
            field="product_discovery",
            agent_name=AgentName.PRODUCT_DISCOVERY,
            runner=run_product_discovery,
        )

    def governance_node(state: ProcurementWorkflowState) -> dict[str, Any]:
        pack = state["pack"]
        results = [
            result
            for result in (
                state.get("document_intelligence"),
                state.get("bid_leveling"),
                state.get("compliance"),
                state.get("schedule_risk"),
                state.get("product_discovery"),
            )
            if result is not None
        ]
        try:
            request = build_request(
                agent_name=AgentName.GOVERNANCE,
                pack=pack,
                run_id=state["run_id"],
                parameters=state.get("parameters", {}),
                specialist_results=results,
            )
            result = run_governance(request, settings=resolved_settings)
            if repository is not None:
                repository.save_agent_result(result)
            return {"governance": result, "workflow_status": result.status}
        except Exception as exc:
            error = _safe_error(AgentName.GOVERNANCE.value, exc)
            return {
                "governance": None,
                "workflow_status": AgentStatus.ERROR,
                "errors": [*state.get("errors", []), error],
            }

    def finalize_node(state: ProcurementWorkflowState) -> dict[str, Any]:
        pack = state["pack"]
        started_at = state["request_metadata"].get("started_at") or utc_now()
        completed_at = utc_now()
        results = [
            result
            for result in (
                state.get("document_intelligence"),
                state.get("bid_leveling"),
                state.get("compliance"),
                state.get("schedule_risk"),
                state.get("product_discovery"),
                state.get("governance"),
            )
            if result is not None
        ]
        specialist_results = [
            result for result in results if result.agent_name != AgentName.GOVERNANCE
        ]
        findings = [finding for result in results for finding in result.findings]
        escalations = [escalation for result in results for escalation in result.escalations]
        for issue in extraction_issues(pack):
            code = (
                EscalationCode(issue.code)
                if issue.code in EscalationCode._value2member_map_
                else EscalationCode.INSUFFICIENT_EVIDENCE
            )
            escalations.append(
                make_escalation(
                    code=code,
                    subject=issue.subject_id or issue.document_id or pack.pack_id,
                    message=issue.message,
                    missing_evidence=issue.missing,
                    severity=issue.severity,
                    blocking=issue.blocking,
                    evidence_ids=[
                        evidence_id
                        for evidence_id in issue.evidence_ids
                        if evidence_id in state["evidence_ids"]
                    ],
                )
            )
        escalations = list(
            {escalation.escalation_id: escalation for escalation in escalations}.values()
        )
        contradictions = [
            contradiction for result in results for contradiction in result.contradictions
        ]
        contradictions = list(
            {
                contradiction.contradiction_id: contradiction for contradiction in contradictions
            }.values()
        )
        errors = [WorkflowError(**error) for error in state.get("errors", [])]
        input_issues = state.get("input_issues", [])
        governance_result = state.get("governance")

        if governance_result is not None:
            governance_payload = GovernancePayload.model_validate(governance_result.payload)
            governance_confidence = governance_result.confidence
        else:
            governance_payload = GovernancePayload(
                recommendation=(
                    RecommendationStatus.ESCALATE
                    if errors or input_issues
                    else RecommendationStatus.NO_RECOMMENDATION
                ),
                recommended_supplier_id=None,
                rationale=(
                    "The workflow stopped before a governance recommendation because required "
                    "inputs or specialist evidence were unavailable. A human reviewer must "
                    "resolve the listed issues."
                ),
                specialist_statuses={},
                blocking_escalations=[issue for issue in escalations if issue.blocking],
                human_review_required=True,
            )
            governance_confidence = None

        if errors:
            status = AgentStatus.ERROR
        elif input_issues:
            status = AgentStatus.INSUFFICIENT_EVIDENCE
        else:
            status = _worst_status([result.status for result in results])

        telemetry = _aggregate_telemetry(results, started_at, completed_at)
        extraction_telemetry = pack.metadata.get("extraction_telemetry")
        if pack.metadata.get("source_mode") == "uploaded_documents" and extraction_telemetry:
            extraction = Telemetry.model_validate(extraction_telemetry)
            telemetry = extraction.model_copy(
                update={"latency_ms": round(telemetry.latency_ms + extraction.latency_ms, 3)}
            )
        confidence = governance_confidence
        if confidence is None and results:
            confidences = [result.confidence for result in results if result.confidence]
            confidence = confidences[-1] if confidences else None

        payload = WorkflowPayload(
            document_intelligence=_payload_or_default(
                state.get("document_intelligence"), DocumentIntelligencePayload
            ),
            bid_leveling=_payload_or_default(
                state.get("bid_leveling"),
                BidLevelingPayload,
                default=BidLevelingPayload(currency=pack.currency),
            ),
            compliance=_payload_or_default(state.get("compliance"), CompliancePayload),
            schedule_risk=_payload_or_default(state.get("schedule_risk"), ScheduleRiskPayload),
            governance=governance_payload,
            product_discovery=_payload_or_default(
                state.get("product_discovery"), ProductDiscoveryPayload, default=None, none_ok=True
            ),
            errors=errors,
            input_issues=input_issues,
            mitigations=build_mitigations(pack, findings, escalations),
        )

        request = build_request(
            agent_name=AgentName.WORKFLOW,
            pack=pack,
            run_id=state["run_id"],
            parameters=state.get("parameters", {}),
            created_at=started_at,
        )
        result = finalize_result(
            request=request,
            agent_name=AgentName.WORKFLOW,
            agent_version="0.1.0",
            status=status,
            summary=(
                f"LangGraph workflow completed with status {status.value}; governance "
                f"recommendation: {governance_payload.recommendation.value}; "
                f"{len(escalations)} escalations."
            ),
            started_at=started_at,
            completed_at=completed_at,
            telemetry=telemetry,
            findings=findings,
            escalations=escalations,
            contradictions=contradictions,
            confidence=confidence,
            payload=payload.model_dump(mode="json"),
        )
        if repository is not None:
            repository.save_workflow_result(
                result,
                [*specialist_results, governance_result]
                if governance_result
                else specialist_results,
            )
        return {
            "result": result,
            "specialist_results": specialist_results,
            "findings": findings,
            "escalations": escalations,
            "contradictions": contradictions,
            "confidence": confidence,
            "telemetry": telemetry,
            "final_recommendation": governance_payload.recommendation.value,
            "workflow_status": status,
        }

    def _after_validation(state: ProcurementWorkflowState) -> str:
        if state.get("workflow_status") == AgentStatus.ERROR or state.get("input_issues"):
            return "finalize"
        return "document_intelligence"

    def _after(node: str) -> Any:
        def route(state: ProcurementWorkflowState) -> str:
            if state.get("workflow_status") == AgentStatus.ERROR:
                return "finalize"
            return node

        return route

    def _after_schedule(state: ProcurementWorkflowState) -> str:
        if state.get("workflow_status") == AgentStatus.ERROR:
            return "finalize"
        return "product_discovery" if state.get("include_product_discovery") else "governance"

    builder = StateGraph(ProcurementWorkflowState)
    builder.add_node("validate_input", validate_input)
    builder.add_node("document_intelligence", document_intelligence_node)
    builder.add_node("bid_leveling", bid_leveling_node)
    builder.add_node("compliance", compliance_node)
    builder.add_node("schedule_risk", schedule_risk_node)
    builder.add_node("product_discovery", product_discovery_node)
    builder.add_node("governance", governance_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "validate_input")
    builder.add_conditional_edges(
        "validate_input",
        _after_validation,
        {"document_intelligence": "document_intelligence", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "document_intelligence",
        _after("bid_leveling"),
        {"bid_leveling": "bid_leveling", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "bid_leveling",
        _after("compliance"),
        {"compliance": "compliance", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "compliance",
        _after("schedule_risk"),
        {"schedule_risk": "schedule_risk", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "schedule_risk",
        _after_schedule,
        {
            "product_discovery": "product_discovery",
            "governance": "governance",
            "finalize": "finalize",
        },
    )
    builder.add_conditional_edges(
        "product_discovery",
        _after("governance"),
        {"governance": "governance", "finalize": "finalize"},
    )
    builder.add_edge("governance", "finalize")
    builder.add_edge("finalize", END)
    return builder.compile()


_MISSING = object()


def _payload_or_default(
    result: AgentResult | None,
    model: type,
    *,
    default: Any = _MISSING,
    none_ok: bool = False,
) -> Any:
    if result is None:
        if none_ok:
            return None
        return model() if default is _MISSING else default
    try:
        return model.model_validate(result.payload)
    except ValidationError:
        if none_ok:
            return None
        return model() if default is _MISSING else default


def _aggregate_telemetry(
    results: list[AgentResult], started_at: Any, completed_at: Any
) -> Telemetry:
    latency_ms = max((completed_at - started_at).total_seconds() * 1000.0, 0.0)
    model_calls = sum(result.telemetry.model_calls for result in results)
    attempted = any(result.telemetry.model_attempted for result in results) or model_calls > 0
    succeeded = any(result.telemetry.model_succeeded for result in results)
    failed = any(result.telemetry.model_failed for result in results)
    if model_calls == 0:
        # Preserve explicit deterministic state; do not fabricate model execution.
        return deterministic_telemetry(latency_ms=round(latency_ms, 3))

    model_results = [result for result in results if result.telemetry.model_calls > 0]
    input_values = [result.telemetry.input_tokens for result in model_results]
    output_values = [result.telemetry.output_tokens for result in model_results]
    cost_values = [result.telemetry.estimated_cost_usd for result in model_results]
    input_tokens = (
        sum(value for value in input_values if value is not None)
        if all(value is not None for value in input_values)
        else None
    )
    output_tokens = (
        sum(value for value in output_values if value is not None)
        if all(value is not None for value in output_values)
        else None
    )
    if input_tokens is None:
        output_tokens = None
    estimated_cost = (
        sum((value for value in cost_values if value is not None), start=0)
        if all(value is not None for value in cost_values)
        else None
    )
    notes = "Aggregated from specialist telemetry; unavailable usage is reported as null."
    if failed and not succeeded:
        notes = "Model execution was attempted but failed safely; no token/cost fabrication."
    elif failed and succeeded:
        notes = "Aggregated from specialist telemetry; some model calls failed safely; successful call usage is reported."
    return Telemetry(
        model=next(
            (result.telemetry.model for result in model_results if result.telemetry.model), None
        ),
        prompt_version=next(
            (
                result.telemetry.prompt_version
                for result in model_results
                if result.telemetry.prompt_version
            ),
            None,
        ),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=estimated_cost,
        latency_ms=round(latency_ms, 3),
        model_calls=model_calls,
        validation_outcome=ValidationOutcome.FAILED if failed else ValidationOutcome.PASSED,
        notes=notes,
        model_attempted=attempted,
        model_succeeded=succeeded,
        model_failed=failed,
    )


def run_graph_workflow(
    pack: ProcurementPack,
    *,
    run_id: str,
    parameters: dict[str, Any] | None = None,
    settings: Settings | None = None,
    repository: ProcurementRepository | None = None,
) -> AgentResult:
    """Run the LangGraph assessment and return the validated workflow envelope."""
    resolved_settings = settings or get_settings()
    observer = get_observer(resolved_settings)
    graph = build_procurement_graph(settings=resolved_settings, repository=repository)
    initial_state: ProcurementWorkflowState = {
        "run_id": run_id,
        "request_metadata": {"started_at": utc_now(), "parameters": parameters or {}},
        "pack": pack,
        "parameters": parameters or {},
        "workflow_status": AgentStatus.OK,
        "errors": [],
        "input_issues": [],
        "specialist_results": [],
    }
    with observer.assessment_trace(
        run_id=run_id,
        pack_id=pack.pack_id,
        synthetic=pack.synthetic,
        parameters=parameters or {},
    ) as trace_ctx:
        final_state = graph.invoke(initial_state)
        result = final_state.get("result")
        if result is None:  # pragma: no cover - defensive guard for graph corruption
            raise RuntimeError("workflow graph completed without a result envelope")
        for key in (
            "document_intelligence",
            "bid_leveling",
            "compliance",
            "schedule_risk",
            "product_discovery",
            "governance",
        ):
            agent_result = final_state.get(key)
            if agent_result is not None:
                observer.record_agent_result(trace_ctx, agent_result)
        observer.finalize_trace(trace_ctx, result)
        observer.flush()
    return result
