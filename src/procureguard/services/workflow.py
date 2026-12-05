"""Deterministic end-to-end orchestration of the specialist agents.

The workflow is a convenience composition. Each specialist remains independently
callable through its own package entry point and does not depend on this module.
"""

from __future__ import annotations

from typing import Any

from procureguard.agents.bid_leveling.agent import run as run_bid_leveling
from procureguard.agents.compliance.agent import run as run_compliance
from procureguard.agents.document_intelligence.agent import run as run_document_intelligence
from procureguard.agents.governance.agent import run as run_governance
from procureguard.agents.schedule_risk.agent import run as run_schedule_risk
from procureguard.config import Settings, get_settings
from procureguard.observability.telemetry import deterministic_telemetry
from procureguard.schemas.agents import (
    BidLevelingPayload,
    CompliancePayload,
    DocumentIntelligencePayload,
    GovernancePayload,
    ScheduleRiskPayload,
    WorkflowPayload,
)
from procureguard.schemas.common import AgentName, AgentStatus, utc_now
from procureguard.schemas.envelope import AgentResult
from procureguard.schemas.procurement import ProcurementPack
from procureguard.services.agent_runtime import build_request, finalize_result


def _worst_status(statuses: list[AgentStatus]) -> AgentStatus:
    order = {
        AgentStatus.OK: 0,
        AgentStatus.INSUFFICIENT_EVIDENCE: 1,
        AgentStatus.ESCALATED: 2,
        AgentStatus.ERROR: 3,
    }
    return max(statuses, key=lambda status: order[status]) if statuses else AgentStatus.OK


def run_workflow(
    pack: ProcurementPack,
    *,
    run_id: str,
    parameters: dict[str, Any] | None = None,
    settings: Settings | None = None,
) -> AgentResult:
    """Run Document Intelligence, Bid Leveling, Compliance, Schedule, and Governance."""
    resolved_settings = settings or get_settings()
    base_parameters = parameters or {}
    started_at = utc_now()

    def specialist(agent_name: AgentName) -> AgentResult:
        return build_request(
            agent_name=agent_name,
            pack=pack,
            run_id=run_id,
            parameters=base_parameters,
        )

    document_result = run_document_intelligence(
        specialist(AgentName.DOCUMENT_INTELLIGENCE),
        settings=resolved_settings,
    )
    bid_result = run_bid_leveling(
        specialist(AgentName.BID_LEVELING),
        settings=resolved_settings,
    )
    compliance_result = run_compliance(
        specialist(AgentName.COMPLIANCE),
        settings=resolved_settings,
    )
    schedule_result = run_schedule_risk(
        specialist(AgentName.SCHEDULE_RISK),
        settings=resolved_settings,
    )

    governance_request = build_request(
        agent_name=AgentName.GOVERNANCE,
        pack=pack,
        run_id=run_id,
        parameters=base_parameters,
        specialist_results=[
            document_result,
            bid_result,
            compliance_result,
            schedule_result,
        ],
    )
    governance_result = run_governance(governance_request, settings=resolved_settings)

    payload = WorkflowPayload(
        document_intelligence=DocumentIntelligencePayload.model_validate(document_result.payload),
        bid_leveling=BidLevelingPayload.model_validate(bid_result.payload),
        compliance=CompliancePayload.model_validate(compliance_result.payload),
        schedule_risk=ScheduleRiskPayload.model_validate(schedule_result.payload),
        governance=GovernancePayload.model_validate(governance_result.payload),
    )

    specialist_results = [
        document_result,
        bid_result,
        compliance_result,
        schedule_result,
        governance_result,
    ]
    findings = [finding for result in specialist_results for finding in result.findings]
    escalations = [escalation for result in specialist_results for escalation in result.escalations]
    escalations = list(
        {escalation.escalation_id: escalation for escalation in escalations}.values()
    )
    contradictions = [
        contradiction for result in specialist_results for contradiction in result.contradictions
    ]
    contradictions = list(
        {contradiction.contradiction_id: contradiction for contradiction in contradictions}.values()
    )
    status = _worst_status([result.status for result in specialist_results])

    completed_at = utc_now()
    latency_ms = max((completed_at - started_at).total_seconds() * 1000.0, 0.0)
    request = build_request(
        agent_name=AgentName.WORKFLOW,
        pack=pack,
        run_id=run_id,
        parameters=base_parameters,
        created_at=started_at,
    )
    return finalize_result(
        request=request,
        agent_name=AgentName.WORKFLOW,
        agent_version="0.1.0",
        status=status,
        summary=(
            f"Workflow completed with status {status.value}; governance recommendation: "
            f"{payload.governance.recommendation.value}."
        ),
        started_at=started_at,
        completed_at=completed_at,
        telemetry=deterministic_telemetry(latency_ms=round(latency_ms, 3)),
        findings=findings,
        escalations=escalations,
        contradictions=contradictions,
        confidence=governance_result.confidence,
        payload=payload.model_dump(mode="json"),
    )
