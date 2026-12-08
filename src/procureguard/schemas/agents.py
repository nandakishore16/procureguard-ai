"""Typed agent payloads.

These models are the validated ``payload`` stored inside :class:`AgentResult`.
They are intentionally explicit so MCP callers and the UI never depend on
free-form prose.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import Field

from procureguard.schemas.common import AgentStatus, Money, Severity, StrictModel
from procureguard.schemas.findings import Contradiction, Escalation


class FactType(StrEnum):
    """Material fact classes extracted by Document Intelligence."""

    SUPPLIER = "supplier"
    PRODUCT = "product"
    QUANTITY = "quantity"
    UNIT = "unit"
    PRICE = "price"
    DATE = "date"
    STANDARD = "standard"
    CLAUSE = "clause"
    OTHER = "other"


class ExtractedFact(StrictModel):
    """A normalized fact with exact source evidence.

    ``source_quote`` and ``page`` preserve the exact snippet and location a fact was
    derived from. Downstream validation uses them to prove the claimed value is
    supported by the cited source text, not merely that an evidence ID exists.
    """

    fact_id: str = Field(min_length=1)
    fact_type: FactType
    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    normalized_value: str | None = None
    document_id: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)
    page: int | None = Field(default=None, ge=1)
    source_quote: str | None = None
    assumptions: list[str] = Field(default_factory=list)


class DocumentExtraction(StrictModel):
    """Extraction result for one supplied document."""

    document_id: str = Field(min_length=1)
    document_type: str = Field(min_length=1)
    title: str = Field(min_length=1)
    page_count: int = Field(ge=0)
    table_count: int = Field(default=0, ge=0)
    facts: list[ExtractedFact] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class DocumentIntelligencePayload(StrictModel):
    """Document Intelligence output.

    ``model_used`` means at least one model call succeeded. The explicit
    attempted/succeeded/failed flags keep an audit trail when a call was attempted
    but rejected or failed.
    """

    documents: list[DocumentExtraction] = Field(default_factory=list)
    fact_count: int = Field(default=0, ge=0)
    missing_information: list[str] = Field(default_factory=list)
    model_used: bool = False
    model_attempted: bool = False
    model_succeeded: bool = False
    model_failed: bool = False


class BidLineEvaluation(StrictModel):
    """Deterministic evaluation of one quotation line."""

    line_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Money | None = None
    extended_price: Money | None = None
    included: bool = True
    evidence_ids: list[str] = Field(default_factory=list)


class BidEvaluation(StrictModel):
    """Normalized evaluated cost for one supplier quotation."""

    quotation_id: str = Field(min_length=1)
    supplier_id: str = Field(min_length=1)
    supplier_name: str = Field(min_length=1)
    currency: str
    eligible: bool
    lines: list[BidLineEvaluation] = Field(default_factory=list)
    subtotal: Money = Field(default=Decimal("0.00"), ge=Decimal("0"))
    freight_cost: Money = Field(default=Decimal("0.00"), ge=Decimal("0"))
    tax_cost: Money = Field(default=Decimal("0.00"), ge=Decimal("0"))
    exclusions_cost: Money = Field(default=Decimal("0.00"), ge=Decimal("0"))
    evaluated_total: Money = Field(default=Decimal("0.00"), ge=Decimal("0"))
    delivery_weeks: int | None = None
    disqualification_reasons: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class BidLevelingPayload(StrictModel):
    """Bid Leveling output with an explicit commercial ranking basis."""

    currency: str
    evaluations: list[BidEvaluation] = Field(default_factory=list)
    ranking: list[str] = Field(default_factory=list)
    lowest_evaluated_supplier_id: str | None = None
    comparison_basis: str = (
        "Evaluated total = priced included lines + freight + tax + explicitly excluded scope. "
        "Only bids with complete prices and matching currency are ranked."
    )
    assumptions: list[str] = Field(default_factory=list)


class ComplianceStatus(StrEnum):
    """Compliance assessment outcome."""

    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    MISSING = "missing"
    UNCERTAIN = "uncertain"
    NOT_APPLICABLE = "not_applicable"


class RequirementAssessment(StrictModel):
    """Deterministic assessment of one requirement for one supplier."""

    requirement_id: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    category: str = Field(min_length=1)
    mandatory: bool
    status: ComplianceStatus
    expected_value: str | None = None
    offered_value: str | None = None
    rationale: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class SupplierCompliance(StrictModel):
    """Compliance report for one supplier."""

    supplier_id: str = Field(min_length=1)
    quotation_id: str = Field(min_length=1)
    assessments: list[RequirementAssessment] = Field(default_factory=list)
    compliant_count: int = Field(default=0, ge=0)
    non_compliant_count: int = Field(default=0, ge=0)
    missing_count: int = Field(default=0, ge=0)
    uncertain_count: int = Field(default=0, ge=0)
    mandatory_violations: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class CompliancePayload(StrictModel):
    """Compliance output across all suppliers."""

    reports: list[SupplierCompliance] = Field(default_factory=list)
    requirement_count: int = Field(default=0, ge=0)


class DeliveryAssessment(StrictModel):
    """Schedule assessment for one supplier commitment."""

    quotation_id: str = Field(min_length=1)
    supplier_id: str = Field(min_length=1)
    supplier_name: str = Field(min_length=1)
    committed_weeks: int | None = None
    issued_date: date | None = None
    promised_date: date | None = None
    required_date: date | None = None
    variance_days: int | None = None
    late: bool = False
    downstream_impact_days: int = Field(default=0, ge=0)
    affected_tasks: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class RiskItem(StrictModel):
    """A schedule or commercial risk with evidence."""

    risk_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    severity: Severity
    mitigation: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class ScheduleRiskPayload(StrictModel):
    """Schedule and delivery-risk output."""

    required_date: date | None = None
    project_finish_target: date | None = None
    impacted_finish_date: date | None = None
    deliveries: list[DeliveryAssessment] = Field(default_factory=list)
    risks: list[RiskItem] = Field(default_factory=list)
    mitigations: list[str] = Field(default_factory=list)


class RecommendationStatus(StrEnum):
    """Governance recommendation status. Never an autonomous approval."""

    RECOMMEND_FOR_REVIEW = "recommend_for_review"
    NO_RECOMMENDATION = "no_recommendation"
    ESCALATE = "escalate"


class GovernancePayload(StrictModel):
    """Governance reviewer output. Always requires a human decision."""

    recommendation: RecommendationStatus
    recommended_supplier_id: str | None = None
    rationale: str = Field(min_length=1)
    specialist_statuses: dict[str, AgentStatus] = Field(default_factory=dict)
    contradictions: list[Contradiction] = Field(default_factory=list)
    blocking_escalations: list[Escalation] = Field(default_factory=list)
    mandatory_violations: list[str] = Field(default_factory=list)
    human_review_required: bool = True
    evidence_ids: list[str] = Field(default_factory=list)


class ProductSuitability(StrEnum):
    """Evidence-supported suitability against the supplied query only."""

    SUITABLE = "suitable"
    PARTIAL = "partial"
    FAILED = "failed"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class ProductConstraintAssessment(StrictModel):
    """One constraint evaluated against a cited catalog attribute."""

    attribute: str
    criterion: str
    actual: str | None = None
    mandatory: bool
    status: ComplianceStatus
    evidence_ids: list[str] = Field(min_length=1)


class ProductAlternative(StrictModel):
    """A supplied catalog product matching the discovery query."""

    catalog_id: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    manufacturer: str = Field(min_length=1)
    description: str = Field(min_length=1)
    match_score: float = Field(ge=0.0, le=1.0)
    suitability: ProductSuitability = ProductSuitability.PARTIAL
    constraints: list[ProductConstraintAssessment] = Field(default_factory=list)
    reference_price: Money | None = None
    currency: str
    attributes: dict[str, str] = Field(default_factory=dict)
    synthetic: bool
    evidence_ids: list[str] = Field(min_length=1)


class ProductDiscoveryPayload(StrictModel):
    """Product Discovery output, clearly separated from verified real-world data."""

    query: dict[str, str] = Field(default_factory=dict)
    matches: list[ProductAlternative] = Field(default_factory=list)
    assessments: list[ProductAlternative] = Field(default_factory=list)
    catalog_synthetic: bool = True
    no_match_reason: str | None = None


class MitigationAction(StrictModel):
    """An evidence-linked request for corrective information or human review."""

    escalation_id: str
    supplier_id: str | None = None
    finding_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    priority: Severity
    action: str
    required_information: list[str] = Field(default_factory=list)


class WorkflowError(StrictModel):
    """A safe workflow-level error recorded during graph routing."""

    error_code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    agent_name: str | None = None


class WorkflowPayload(StrictModel):
    """Aggregate output of the deterministic specialist workflow."""

    document_intelligence: DocumentIntelligencePayload
    bid_leveling: BidLevelingPayload
    compliance: CompliancePayload
    schedule_risk: ScheduleRiskPayload
    governance: GovernancePayload
    product_discovery: ProductDiscoveryPayload | None = None
    errors: list[WorkflowError] = Field(default_factory=list)
    input_issues: list[str] = Field(default_factory=list)
    mitigations: list[MitigationAction] = Field(default_factory=list)
