"""Validated HTTP and MCP-facing API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from procureguard.schemas.common import StrictModel
from procureguard.schemas.envelope import AgentResult
from procureguard.schemas.procurement import ProcurementDocument, ProcurementPackInput


class DatasetInfo(StrictModel):
    """Metadata for one bundled procurement dataset."""

    dataset_id: str
    pack_id: str
    slug: str
    title: str
    description: str = ""
    synthetic: bool
    classification: str
    currency: str = "USD"
    projects: list[str] = Field(default_factory=list)
    path: str


class DatasetListResponse(StrictModel):
    """Bundled datasets available to API and MCP callers."""

    datasets: list[DatasetInfo]


class AssessmentRequest(StrictModel):
    """Request a full assessment from a pack, documents, or a bundled dataset."""

    pack: ProcurementPackInput | None = None
    documents: list[ProcurementDocument] = Field(default_factory=list)
    dataset_id: str = "dc-electrical-01"
    run_id: str | None = Field(default=None, min_length=1, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _require_a_source(self) -> AssessmentRequest:
        if self.pack is not None and self.documents:
            raise ValueError("provide either a pack or documents, not both")
        if self.pack is None and not self.documents and not self.dataset_id.strip():
            raise ValueError("provide a pack, documents, or a dataset_id")
        return self


class AgentInvocationRequest(StrictModel):
    """Invoke one specialist independently from a pack, documents, or a dataset."""

    pack: ProcurementPackInput | None = None
    documents: list[ProcurementDocument] = Field(default_factory=list)
    dataset_id: str = "dc-electrical-01"
    run_id: str | None = Field(default=None, min_length=1, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)
    specialist_results: list[AgentResult] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_a_source(self) -> AgentInvocationRequest:
        if self.pack is not None and self.documents:
            raise ValueError("provide either a pack or documents, not both")
        return self


class RunRecord(StrictModel):
    """Persisted workflow run summary and validated result envelope."""

    run_id: str
    pack_id: str | None = None
    synthetic: bool
    agent_name: str
    status: str
    summary: str
    recommendation: str | None = None
    recommended_supplier_id: str | None = None
    confidence_score: float | None = None
    started_at: datetime
    completed_at: datetime
    latency_ms: float
    model_calls: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: str | None = None
    schema_version: str
    payload: dict[str, Any]
    result: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class RunListResponse(StrictModel):
    """List of persisted runs."""

    runs: list[RunRecord]


class EventRecord(StrictModel):
    """Persisted agent execution event."""

    event_id: int
    run_id: str
    agent_name: str
    status: str
    summary: str
    started_at: datetime
    completed_at: datetime
    latency_ms: float
    model: str | None = None
    prompt_version: str | None = None
    model_calls: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: str | None = None
    findings_count: int
    escalations_count: int
    contradictions_count: int
    payload: dict[str, Any]
    created_at: datetime


class EventListResponse(StrictModel):
    """Agent events for one run."""

    run_id: str
    events: list[EventRecord]


class FindingRecord(StrictModel):
    """Persisted evidence-backed finding."""

    run_id: str
    finding_id: str
    agent_name: str
    category: str
    status: str
    statement: str
    evidence_ids: list[str]
    confidence_score: float
    subject_id: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime


class FindingListResponse(StrictModel):
    """Findings for one run."""

    run_id: str
    findings: list[FindingRecord]


class EscalationRecord(StrictModel):
    """Persisted human escalation."""

    run_id: str
    escalation_id: str
    agent_name: str
    code: str
    severity: str
    message: str
    missing_evidence: list[str] = Field(default_factory=list)
    suggested_owner: str
    blocking: bool
    subject_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    created_at: datetime


class EscalationListResponse(StrictModel):
    """Escalations for one run."""

    run_id: str
    escalations: list[EscalationRecord]


class MetricsResponse(StrictModel):
    """Measured latency and model usage for one run."""

    run_id: str
    status: str
    latency_ms: float
    model_calls: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: str | None = None
    agent_event_count: int
    finding_count: int
    escalation_count: int
    per_agent: dict[str, dict[str, Any]]


HumanReviewDecision = Literal[
    "accept_recommendation",
    "reject_recommendation",
    "request_more_information",
]


class HumanReviewRequest(StrictModel):
    """Internal advisory human review decision. Never a procurement execution."""

    decision: HumanReviewDecision
    reviewer: str = Field(min_length=1, max_length=200)
    rationale: str = Field(min_length=1, max_length=4000)


class HumanReviewRecord(StrictModel):
    """Persisted advisory review record."""

    review_id: int
    run_id: str
    decision: str
    reviewer: str
    rationale: str
    advisory: bool
    created_at: datetime


class HumanReviewListResponse(StrictModel):
    """Advisory reviews for one run."""

    run_id: str
    reviews: list[HumanReviewRecord]


class UploadResponse(StrictModel):
    """Result of safe ingestion of one uploaded document."""

    filename: str
    stored_path: str
    document: ProcurementDocument
    evidence_count: int
    synthetic: bool
