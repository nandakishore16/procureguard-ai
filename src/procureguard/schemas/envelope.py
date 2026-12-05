"""Cross-agent request, result, and error envelopes.

Every agent accepts :class:`AgentRequest` and returns :class:`AgentResult`. The
same schema version is present in every envelope. Evidence IDs referenced by
findings, escalations, or contradictions must exist in ``request.pack.evidence``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, model_validator

from procureguard.core.errors import ErrorCode, EvidenceValidationError
from procureguard.schemas.common import (
    SCHEMA_VERSION,
    AgentName,
    AgentStatus,
    StrictModel,
    TimestampedModel,
    utc_now,
)
from procureguard.schemas.confidence import Confidence
from procureguard.schemas.findings import Contradiction, Escalation, Finding
from procureguard.schemas.procurement import ProcurementPack
from procureguard.schemas.telemetry import Telemetry


class AgentResult(StrictModel):
    """Common result envelope returned by every specialist agent."""

    schema_version: str = Field(default=SCHEMA_VERSION, min_length=1)
    run_id: str = Field(min_length=1)
    agent_name: AgentName
    agent_version: str = Field(min_length=1)
    pack_id: str | None = None
    synthetic: bool | None = Field(
        default=None, description="Synthetic-data marker propagated from the supplied pack."
    )
    status: AgentStatus
    summary: str = Field(min_length=1)
    started_at: datetime
    completed_at: datetime
    findings: list[Finding] = Field(default_factory=list)
    escalations: list[Escalation] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    confidence: Confidence | None = None
    telemetry: Telemetry
    payload: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _ordered_timestamps(self) -> AgentResult:
        if self.completed_at < self.started_at:
            raise ValueError("completed_at cannot precede started_at")
        return self

    def referenced_evidence_ids(self) -> set[str]:
        """Return every evidence ID referenced anywhere in this result."""
        ids: set[str] = set()
        for finding in self.findings:
            ids.update(finding.evidence_ids)
        for escalation in self.escalations:
            ids.update(escalation.evidence_ids)
        for contradiction in self.contradictions:
            ids.update(contradiction.evidence_ids)
        return ids

    def validate_evidence(self, known_evidence_ids: set[str]) -> None:
        """Reject any finding, escalation, or contradiction with dangling evidence."""
        missing = self.referenced_evidence_ids() - known_evidence_ids
        if missing:
            raise EvidenceValidationError(
                "agent result references evidence that is not in the supplied pack",
                details={"missing_evidence_ids": sorted(missing), "run_id": self.run_id},
            )


class AgentRequest(TimestampedModel):
    """Common request envelope for every specialist agent and workflow."""

    schema_version: str = Field(default=SCHEMA_VERSION, min_length=1)
    run_id: str = Field(min_length=1)
    agent_name: AgentName
    created_at: datetime = Field(default_factory=utc_now)
    pack: ProcurementPack
    specialist_results: list[AgentResult] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _supported_schema_version(self) -> AgentRequest:
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(
                f"unsupported schema_version {self.schema_version!r}; expected {SCHEMA_VERSION!r}"
            )
        return self

    def known_evidence_ids(self) -> set[str]:
        """Return the evidence IDs available to this request."""
        return {record.evidence_id for record in self.pack.evidence}


class ErrorEnvelope(StrictModel):
    """Safe structured error returned when an agent rejects a request."""

    schema_version: str = Field(default=SCHEMA_VERSION, min_length=1)
    error_code: ErrorCode
    message: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)
    run_id: str | None = None
    agent_name: AgentName | None = None
    timestamp: datetime = Field(default_factory=utc_now)
