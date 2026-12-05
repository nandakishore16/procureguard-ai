"""Deterministic test factories for procurement packs and agent requests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from procureguard.schemas.common import AgentName
from procureguard.schemas.envelope import AgentRequest
from procureguard.schemas.procurement import (
    DocumentPage,
    ProcurementDocument,
    ProcurementPack,
    ProcurementPackInput,
    ProductCatalog,
    ProductCatalogEntry,
    PurchaseOrderRecord,
    QuoteLineItem,
    RFQDocument,
    RFQLineItem,
    ScheduleDependency,
    SchedulePlan,
    ScheduleTask,
    ScopeExclusion,
    SubmittalItem,
    SupplierQuotation,
    SupplierSubmittal,
    TechnicalRequirement,
)
from procureguard.services.agent_runtime import build_request
from procureguard.services.evidence import normalize_pack

BASE_DATE = date(2026, 12, 1)

REQUIREMENTS = [
    TechnicalRequirement(
        requirement_id="R-RATING",
        category="ups_rating",
        statement="UPS rating shall be at least 500 kVA.",
        mandatory=True,
        expected_value="500",
        unit="kVA",
    ),
    TechnicalRequirement(
        requirement_id="R-EFF",
        category="ups_efficiency",
        statement="UPS efficiency shall be at least 96 percent.",
        mandatory=True,
        expected_value="96",
        unit="percent",
    ),
    TechnicalRequirement(
        requirement_id="R-TRANSFER",
        category="ats_transfer_time",
        statement="ATS transfer time shall be no more than 100 ms.",
        mandatory=True,
        expected_value="100",
        unit="ms",
    ),
    TechnicalRequirement(
        requirement_id="R-IMP",
        category="transformer_impedance",
        statement="Transformer impedance shall be 5.75 percent with tolerance 0.25.",
        mandatory=False,
        expected_value="5.75",
        unit="percent",
        tolerance="0.25",
    ),
]


def line(
    line_id: str = "L1",
    *,
    unit_price: str | None = "100.00",
    quantity: str = "2",
    unit: str = "ea",
    description: str = "Test equipment",
    included: bool = True,
    notes: list[str] | None = None,
) -> QuoteLineItem:
    """Build one quotation line."""
    return QuoteLineItem(
        line_id=line_id,
        description=description,
        product_code=f"PROD-{line_id}",
        quantity=Decimal(quantity),
        unit=unit,
        unit_price=None if unit_price is None else Decimal(unit_price),
        included=included,
        notes=notes or [],
    )


def quotation(
    supplier_id: str = "SUP-A",
    *,
    quotation_id: str | None = None,
    lines: list[QuoteLineItem] | None = None,
    exclusions: list[ScopeExclusion] | None = None,
    freight_cost: str | None = None,
    freight_included: bool = True,
    tax_rate: str | None = "0.00",
    tax_included: bool = False,
    delivery_weeks: int | None = 10,
    currency: str = "USD",
    issued_date: date = BASE_DATE,
    notes: list[str] | None = None,
) -> SupplierQuotation:
    """Build one supplier quotation."""
    return SupplierQuotation(
        quotation_id=quotation_id or f"Q-{supplier_id}",
        supplier_id=supplier_id,
        supplier_name=f"{supplier_id} Synthetic Vendor",
        currency=currency,
        issued_date=issued_date,
        line_items=lines if lines is not None else [line()],
        exclusions=exclusions or [],
        freight_cost=None if freight_cost is None else Decimal(freight_cost),
        freight_included=freight_included,
        tax_rate=None if tax_rate is None else Decimal(tax_rate),
        tax_included=tax_included,
        delivery_weeks=delivery_weeks,
        notes=notes or [],
    )


def submittal(
    supplier_id: str = "SUP-A",
    *,
    submittal_id: str | None = None,
    items: list[SubmittalItem] | None = None,
    quotation_id: str | None = None,
) -> SupplierSubmittal:
    """Build one supplier submittal."""
    return SupplierSubmittal(
        submittal_id=submittal_id or f"SUB-{supplier_id}",
        supplier_id=supplier_id,
        quotation_id=quotation_id or f"Q-{supplier_id}",
        submitted_date=BASE_DATE,
        items=items
        if items is not None
        else [
            SubmittalItem(
                requirement_id="R-RATING",
                offered_value="500",
                unit="kVA",
                documentation_attached=True,
            ),
            SubmittalItem(
                requirement_id="R-EFF",
                offered_value="96.5",
                unit="percent",
                documentation_attached=True,
            ),
            SubmittalItem(
                requirement_id="R-TRANSFER",
                offered_value="95",
                unit="ms",
                documentation_attached=True,
            ),
            SubmittalItem(
                requirement_id="R-IMP",
                offered_value="5.80",
                unit="percent",
                documentation_attached=True,
            ),
        ],
    )


def schedule(
    *,
    tasks: list[ScheduleTask] | None = None,
    dependencies: list[ScheduleDependency] | None = None,
    finish_target: date | None = date(2027, 5, 1),
) -> SchedulePlan:
    """Build a minimal project schedule."""
    return SchedulePlan(
        schedule_id="SCH-1",
        project_start=BASE_DATE,
        project_finish_target=finish_target,
        tasks=tasks
        if tasks is not None
        else [
            ScheduleTask(
                task_id="T-PROC",
                name="Procure",
                required_on_site_date=date(2027, 3, 15),
                requires_equipment=True,
            ),
            ScheduleTask(
                task_id="T-INSTALL",
                name="Install",
                required_on_site_date=date(2027, 3, 25),
            ),
        ],
        dependencies=dependencies
        if dependencies is not None
        else [
            ScheduleDependency(
                dependency_id="D1",
                predecessor_id="T-PROC",
                successor_id="T-INSTALL",
            )
        ],
    )


def rfq(*, issued_date: date = BASE_DATE) -> RFQDocument:
    """Build a minimal RFQ."""
    return RFQDocument(
        rfq_id="RFQ-1",
        project_name="Synthetic Test Project",
        issued_date=issued_date,
        required_on_site_date=date(2027, 3, 15),
        currency="USD",
        line_items=[
            RFQLineItem(
                line_id="L1",
                description="Test equipment",
                quantity=Decimal("2"),
                unit="ea",
            )
        ],
    )


def document(
    document_id: str = "DOC-1",
    *,
    document_type: str = "supplier_quotation",
    text: str = (
        "Supplier: Test Vendor\n"
        "Quotation: Q-SUP-A\n"
        "Issued date: 2026-12-01\n"
        "Product SYN-1 quantity 2 unit ea unit price USD 100.00\n"
        "Delivery: 10 weeks"
    ),
) -> ProcurementDocument:
    """Build a one-page document."""
    return ProcurementDocument(
        document_id=document_id,
        document_type=document_type,
        title=f"Test document {document_id}",
        issued_date=BASE_DATE,
        pages=[DocumentPage(page_number=1, text=text)],
    )


def catalog(entries: list[ProductCatalogEntry] | None = None) -> ProductCatalog:
    """Build a synthetic catalog."""
    return ProductCatalog(
        catalog_id="CAT-1",
        entries=entries
        if entries is not None
        else [
            ProductCatalogEntry(
                catalog_id="CAT-1",
                product_id="P-UPS-1",
                manufacturer="Test Manufacturer",
                category="ups",
                description="500 kVA UPS",
                attributes={"rating_kva": "500", "efficiency_percent": "96.2"},
                unit="ea",
                reference_price=Decimal("40000.00"),
            ),
            ProductCatalogEntry(
                catalog_id="CAT-1",
                product_id="P-UPS-2",
                manufacturer="Other Manufacturer",
                category="ups",
                description="600 kVA UPS",
                attributes={"rating_kva": "600", "efficiency_percent": "97.0"},
                unit="ea",
                reference_price=Decimal("48000.00"),
            ),
            ProductCatalogEntry(
                catalog_id="CAT-1",
                product_id="P-PDU-1",
                manufacturer="Test Manufacturer",
                category="pdu",
                description="800 kVA PDU",
                attributes={"rating_kva": "800"},
                unit="ea",
                reference_price=Decimal("20000.00"),
            ),
        ],
    )


def purchase_order(
    *,
    po_id: str = "PO-1",
    read_only: bool = True,
    supplier_id: str = "SUP-A",
) -> PurchaseOrderRecord:
    """Build a read-only historical purchase-order record."""
    return PurchaseOrderRecord(
        po_id=po_id,
        supplier_id=supplier_id,
        issued_date=BASE_DATE,
        total=Decimal("1000.00"),
        currency="USD",
        read_only=read_only,
    )


def make_pack(
    *,
    pack_id: str = "pack-test",
    quotations: list[SupplierQuotation] | None = None,
    technical_requirements: list[TechnicalRequirement] | None = None,
    submittals: list[SupplierSubmittal] | None = None,
    schedule_plan: SchedulePlan | None = None,
    documents: list[ProcurementDocument] | None = None,
    product_catalog: ProductCatalog | None = None,
    purchase_orders: list[PurchaseOrderRecord] | None = None,
    excluded_scope: list[ScopeExclusion] | None = None,
    rfq_document: RFQDocument | None = None,
    metadata: dict[str, Any] | None = None,
) -> ProcurementPack:
    """Build a normalized test pack with deterministic evidence."""
    pack_input = ProcurementPackInput(
        pack_id=pack_id,
        title="Synthetic Test Pack",
        synthetic=True,
        currency="USD",
        rfq=rfq_document if rfq_document is not None else rfq(),
        quotations=[quotation()] if quotations is None else quotations,
        technical_requirements=(
            REQUIREMENTS if technical_requirements is None else technical_requirements
        ),
        submittals=[submittal()] if submittals is None else submittals,
        schedule=schedule_plan if schedule_plan is not None else schedule(),
        excluded_scope=excluded_scope or [],
        purchase_orders=purchase_orders or [],
        catalog=product_catalog,
        documents=[document()] if documents is None else documents,
        metadata=metadata or {},
    )
    return normalize_pack(pack_input)


def make_request(
    pack: ProcurementPack,
    agent_name: AgentName = AgentName.BID_LEVELING,
    *,
    run_id: str = "run-test",
    parameters: dict[str, Any] | None = None,
    specialist_results: list[Any] | None = None,
) -> AgentRequest:
    """Build a validated agent request."""
    return build_request(
        agent_name=agent_name,
        pack=pack,
        run_id=run_id,
        parameters=parameters,
        specialist_results=specialist_results,
    )
