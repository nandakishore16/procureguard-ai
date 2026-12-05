"""Shared runtime helpers for building validated agent requests and results."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from procureguard.schemas.common import AgentName, AgentStatus, utc_now
from procureguard.schemas.confidence import Confidence
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.schemas.findings import Contradiction, Escalation, Finding
from procureguard.schemas.procurement import ProcurementPack
from procureguard.schemas.telemetry import Telemetry
from procureguard.services.evidence import EvidenceLedger


def build_request(
    *,
    agent_name: AgentName,
    pack: ProcurementPack,
    run_id: str,
    parameters: dict[str, Any] | None = None,
    specialist_results: list[AgentResult] | None = None,
    created_at: datetime | None = None,
) -> AgentRequest:
    """Build a validated request envelope."""
    return AgentRequest(
        run_id=run_id,
        agent_name=agent_name,
        created_at=created_at or utc_now(),
        pack=pack,
        parameters=parameters or {},
        specialist_results=specialist_results or [],
    )


def finalize_result(
    *,
    request: AgentRequest,
    agent_name: AgentName,
    agent_version: str,
    status: AgentStatus,
    summary: str,
    started_at: datetime,
    completed_at: datetime,
    telemetry: Telemetry,
    findings: list[Finding] | None = None,
    escalations: list[Escalation] | None = None,
    contradictions: list[Contradiction] | None = None,
    confidence: Confidence | None = None,
    payload: dict[str, Any] | None = None,
) -> AgentResult:
    """Build a result and validate every evidence citation against the request pack."""
    result = AgentResult(
        run_id=request.run_id,
        agent_name=agent_name,
        agent_version=agent_version,
        pack_id=request.pack.pack_id,
        synthetic=request.pack.synthetic,
        status=status,
        summary=summary,
        started_at=started_at,
        completed_at=completed_at,
        findings=findings or [],
        escalations=escalations or [],
        contradictions=contradictions or [],
        confidence=confidence,
        telemetry=telemetry,
        payload=payload or {},
    )
    EvidenceLedger(request.pack.evidence).validate_result(result)
    return result


def status_from_escalations(
    escalations: list[Escalation],
    *,
    findings: list[Finding] | None = None,
) -> AgentStatus:
    """Derive a conservative agent status from escalations and findings."""
    if any(escalation.blocking for escalation in escalations):
        return AgentStatus.ESCALATED
    if escalations:
        return AgentStatus.INSUFFICIENT_EVIDENCE
    if findings and any(finding.status.value == "fail" for finding in findings):
        return AgentStatus.OK
    return AgentStatus.OK
