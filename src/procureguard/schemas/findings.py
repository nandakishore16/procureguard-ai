"""Findings and human-escalation contracts."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from procureguard.schemas.common import FindingStatus, Severity, StrictModel
from procureguard.schemas.confidence import Confidence


class EscalationCode(StrEnum):
    """Stable human-escalation reason codes."""

    MISSING_DOCUMENT = "missing_document"
    MISSING_PAGE = "missing_page"
    MISSING_TABLE = "missing_table"
    MISSING_PRICE = "missing_price"
    MISSING_QUANTITY = "missing_quantity"
    MISSING_FIELD = "missing_field"
    MISSING_DATE = "missing_date"
    MISSING_REQUIREMENT = "missing_requirement"
    MISSING_SUBMITTAL = "missing_submittal"
    MISSING_SPECIALIST_OUTPUT = "missing_specialist_output"
    INCOMPATIBLE_UNITS = "incompatible_units"
    CURRENCY_MISMATCH = "currency_mismatch"
    AMBIGUOUS_SCOPE = "ambiguous_scope"
    CONTRADICTORY_TERMS = "contradictory_terms"
    CONTRADICTORY_DOCUMENTS = "contradictory_documents"
    INVALID_EVIDENCE = "invalid_evidence"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    LOW_CONFIDENCE = "low_confidence"
    POLICY_VIOLATION = "policy_violation"
    MANDATORY_REQUIREMENT_VIOLATION = "mandatory_requirement_violation"
    UNVERIFIABLE_REQUIREMENT = "unverifiable_requirement"
    UNSUPPORTED_LEAD_TIME = "unsupported_lead_time"
    IMPOSSIBLE_SEQUENCE = "impossible_sequence"
    LATE_DELIVERY = "late_delivery"
    NO_ELIGIBLE_SUPPLIER = "no_eligible_supplier"
    NO_CATALOG_MATCH = "no_catalog_match"
    MODEL_OUTPUT_REJECTED = "model_output_rejected"
    READ_ONLY_VIOLATION = "read_only_violation"


class Escalation(StrictModel):
    """An explicit request for a human to resolve missing or conflicting evidence."""

    escalation_id: str = Field(min_length=1)
    code: EscalationCode
    severity: Severity
    message: str = Field(min_length=1)
    missing_evidence: list[str] = Field(default_factory=list)
    suggested_owner: str = Field(default="procurement_reviewer")
    blocking: bool = Field(default=True)
    subject_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class Finding(StrictModel):
    """A material statement backed by at least one evidence reference."""

    finding_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    status: FindingStatus
    statement: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)
    confidence: Confidence
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    subject_id: str | None = None


class Contradiction(StrictModel):
    """A conflict detected between documents or specialist outputs."""

    contradiction_id: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    description: str = Field(min_length=1)
    severity: Severity
    evidence_ids: list[str] = Field(min_length=1)
