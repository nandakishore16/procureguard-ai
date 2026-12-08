"""Procurement domain contracts shared by all specialist agents.

All money-affecting values use :class:`decimal.Decimal`. Structured data and
documents carry an explicit ``synthetic`` flag so callers can distinguish
synthetic demonstration data from supplied real-world pack data.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Self

from pydantic import Field, model_validator

from procureguard.schemas.common import (
    Currency,
    Money,
    Quantity,
    Rate,
    StrictModel,
    TimestampedModel,
    utc_now,
)
from procureguard.schemas.evidence import EvidenceRecord
from procureguard.schemas.telemetry import Telemetry


class DocumentTable(StrictModel):
    """A table extracted from one document page."""

    table_id: str = Field(min_length=1)
    caption: str | None = None
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)


class DocumentPage(StrictModel):
    """One page of normalized document text and tables."""

    page_number: int = Field(ge=1)
    text: str = ""
    tables: list[DocumentTable] = Field(default_factory=list)


class ProcurementDocument(StrictModel):
    """A supplied procurement document with page-level provenance."""

    document_id: str = Field(min_length=1)
    document_type: str = Field(min_length=1)
    title: str = Field(min_length=1)
    revision: str | None = None
    issued_date: date | None = None
    supplier_id: str | None = None
    source_path: str | None = None
    pages: list[DocumentPage] = Field(default_factory=list)
    synthetic: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class RFQLineItem(StrictModel):
    """A requested equipment line in the RFQ.

    ``product_code`` is optional and preserved only when the supplied document
    states it. It is used to reconcile a supplier's quoted line with the requested
    line without inventing an identifier.
    """

    line_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    quantity: Quantity = Field(gt=Decimal("0"))
    unit: str = Field(min_length=1)
    product_code: str | None = None
    required_specs: list[str] = Field(default_factory=list)


class RFQDocument(StrictModel):
    """Request for quotation header and requested lines."""

    rfq_id: str = Field(min_length=1)
    project_name: str = Field(min_length=1)
    issued_date: date
    required_on_site_date: date
    currency: Currency
    line_items: list[RFQLineItem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class QuoteLineItem(StrictModel):
    """One priced or unpriced supplier quotation line."""

    line_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    product_code: str | None = None
    quantity: Quantity = Field(gt=Decimal("0"))
    unit: str = Field(min_length=1)
    unit_price: Money | None = Field(default=None, ge=Decimal("0"))
    included: bool = True
    notes: list[str] = Field(default_factory=list)


class ScopeExclusion(StrictModel):
    """An item explicitly excluded from a quotation or base scope."""

    exclusion_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    category: str = "general"
    estimated_cost: Money | None = Field(default=None, ge=Decimal("0"))


class SupplierQuotation(StrictModel):
    """A supplier's structured commercial offer."""

    quotation_id: str = Field(min_length=1)
    supplier_id: str = Field(min_length=1)
    supplier_name: str = Field(min_length=1)
    currency: Currency
    issued_date: date | None = None
    valid_until: date | None = None
    line_items: list[QuoteLineItem] = Field(default_factory=list)
    exclusions: list[ScopeExclusion] = Field(default_factory=list)
    freight_cost: Money | None = Field(default=None, ge=Decimal("0"))
    freight_included: bool = False
    tax_rate: Rate | None = None
    tax_included: bool = False
    payment_terms: str | None = None
    delivery_weeks: int | None = Field(default=None, ge=0)
    notes: list[str] = Field(default_factory=list)
    synthetic: bool = True


class TechnicalRequirement(StrictModel):
    """A requirement extracted from a specification or RFQ."""

    requirement_id: str = Field(min_length=1)
    category: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    mandatory: bool = True
    expected_value: str | None = None
    unit: str | None = None
    tolerance: str | None = None
    standard_reference: str | None = None


class SubmittalItem(StrictModel):
    """A supplier's response to one technical requirement."""

    requirement_id: str = Field(min_length=1)
    offered_value: str | None = None
    unit: str | None = None
    product_code: str | None = None
    manufacturer: str | None = None
    documentation_attached: bool = False
    notes: list[str] = Field(default_factory=list)


class SupplierSubmittal(StrictModel):
    """A supplier submittal package for one quotation."""

    submittal_id: str = Field(min_length=1)
    supplier_id: str = Field(min_length=1)
    quotation_id: str = Field(min_length=1)
    submitted_date: date | None = None
    items: list[SubmittalItem] = Field(default_factory=list)
    synthetic: bool = True


class ScheduleTask(StrictModel):
    """A project task with an optional required on-site date."""

    task_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    required_on_site_date: date | None = None
    duration_days: int = Field(default=0, ge=0)
    requires_equipment: bool = False
    milestone: bool = False


class ScheduleDependency(StrictModel):
    """A finish-to-start dependency between two tasks."""

    dependency_id: str = Field(min_length=1)
    predecessor_id: str = Field(min_length=1)
    successor_id: str = Field(min_length=1)
    lag_days: int = 0


class SchedulePlan(StrictModel):
    """Project schedule and dependency graph."""

    schedule_id: str = Field(min_length=1)
    project_start: date | None = None
    project_finish_target: date | None = None
    tasks: list[ScheduleTask] = Field(default_factory=list)
    dependencies: list[ScheduleDependency] = Field(default_factory=list)
    synthetic: bool = True


class PurchaseOrderStatus(StrEnum):
    """Status of a historical, read-only purchase-order record."""

    HISTORICAL = "historical"
    CANCELLED = "cancelled"
    DRAFT_REFERENCE = "draft_reference"


class PurchaseOrderRecord(StrictModel):
    """A read-only purchase-order record supplied for context only.

    ProcureGuard never creates, approves, or transmits purchase orders.
    """

    po_id: str = Field(min_length=1)
    supplier_id: str = Field(min_length=1)
    issued_date: date
    status: PurchaseOrderStatus = PurchaseOrderStatus.HISTORICAL
    total: Money = Field(ge=Decimal("0"))
    currency: Currency
    line_count: int = Field(default=0, ge=0)
    notes: list[str] = Field(default_factory=list)
    read_only: bool = True
    synthetic: bool = True


class ProductCatalogEntry(StrictModel):
    """A catalog product. Attributes stay as text so no value is invented."""

    catalog_id: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    manufacturer: str = Field(min_length=1)
    category: str = Field(min_length=1)
    description: str = Field(min_length=1)
    attributes: dict[str, str] = Field(default_factory=dict)
    unit: str = "ea"
    reference_price: Money | None = Field(default=None, ge=Decimal("0"))
    currency: Currency = "USD"
    synthetic: bool = True
    source_note: str = "Synthetic catalog entry; not a verified real-world product."


class ProductCatalog(StrictModel):
    """A supplied product catalog. Every entry must be traceable to the catalog."""

    catalog_id: str = Field(min_length=1)
    entries: list[ProductCatalogEntry] = Field(default_factory=list)
    synthetic: bool = True
    source_note: str = "Synthetic catalog data; not verified real-world availability."


class ProcurementPackInput(TimestampedModel):
    """Pack metadata before evidence normalization."""

    pack_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = ""
    synthetic: bool = True
    currency: Currency = "USD"
    rfq: RFQDocument | None = None
    quotations: list[SupplierQuotation] = Field(default_factory=list)
    technical_requirements: list[TechnicalRequirement] = Field(default_factory=list)
    submittals: list[SupplierSubmittal] = Field(default_factory=list)
    schedule: SchedulePlan | None = None
    excluded_scope: list[ScopeExclusion] = Field(default_factory=list)
    purchase_orders: list[PurchaseOrderRecord] = Field(default_factory=list)
    catalog: ProductCatalog | None = None
    documents: list[ProcurementDocument] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _require_unique_ids(self) -> Self:
        quotation_ids = [quotation.quotation_id for quotation in self.quotations]
        if len(quotation_ids) != len(set(quotation_ids)):
            raise ValueError("quotation_id values must be unique")
        supplier_ids = [quotation.supplier_id for quotation in self.quotations]
        if len(supplier_ids) != len(set(supplier_ids)):
            raise ValueError("supplier_id values must be unique per pack")
        requirement_ids = [item.requirement_id for item in self.technical_requirements]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("requirement_id values must be unique")
        document_ids = [document.document_id for document in self.documents]
        if len(document_ids) != len(set(document_ids)):
            raise ValueError("document_id values must be unique")
        return self


class ProcurementPack(ProcurementPackInput):
    """A complete procurement pack with a normalized evidence ledger."""

    evidence: list[EvidenceRecord] = Field(default_factory=list)
    extraction_telemetry: Telemetry | None = Field(default=None, exclude=True)
