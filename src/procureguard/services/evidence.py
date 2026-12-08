"""Evidence ledger, stable ID helpers, and pack evidence normalization.

The ledger stores normalized evidence once. Findings cite ``evidence_id`` values;
the ledger verifies that every cited record exists and, when a reference includes a
quote or locator, that it matches the stored source content.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from procureguard.core.errors import ErrorCode, EvidenceValidationError
from procureguard.schemas.common import AgentName, utc_now
from procureguard.schemas.envelope import AgentResult
from procureguard.schemas.evidence import EvidenceRecord, EvidenceRef
from procureguard.schemas.findings import Contradiction, Escalation, Finding
from procureguard.schemas.procurement import ProcurementPack, ProcurementPackInput

_WHITESPACE = re.compile(r"\s+")


def normalize_text(value: str) -> str:
    """Normalize text for quote matching without changing meaning."""
    return _WHITESPACE.sub(" ", value).strip().casefold()


def page_evidence_id(document_id: str, page: int) -> str:
    """Return the stable evidence ID for a document page."""
    return f"ev:{document_id}:p{page}"


def table_row_evidence_id(document_id: str, page: int, table_id: str, row: int) -> str:
    """Return the stable evidence ID for a table row."""
    return f"ev:{document_id}:p{page}:t{table_id}:r{row}"


def quote_line_evidence_id(quotation_id: str, line_id: str) -> str:
    """Return the stable evidence ID for a quotation line."""
    return f"ev:{quotation_id}:line:{line_id}"


def quote_delivery_evidence_id(quotation_id: str) -> str:
    """Return the stable evidence ID for a quotation delivery commitment."""
    return f"ev:{quotation_id}:field:delivery_weeks"


def quote_freight_evidence_id(quotation_id: str) -> str:
    """Return the stable evidence ID for quotation freight terms."""
    return f"ev:{quotation_id}:field:freight"


def quote_tax_evidence_id(quotation_id: str) -> str:
    """Return the stable evidence ID for quotation tax terms."""
    return f"ev:{quotation_id}:field:tax"


def exclusion_evidence_id(owner_id: str, exclusion_id: str) -> str:
    """Return the stable evidence ID for an exclusion."""
    return f"ev:{owner_id}:exclusion:{exclusion_id}"


def requirement_evidence_id(requirement_id: str) -> str:
    """Return the stable evidence ID for a technical requirement."""
    return f"ev:requirement:{requirement_id}"


def submittal_item_evidence_id(submittal_id: str, requirement_id: str) -> str:
    """Return the stable evidence ID for one submittal response."""
    return f"ev:{submittal_id}:item:{requirement_id}"


def task_evidence_id(task_id: str) -> str:
    """Return the stable evidence ID for a schedule task."""
    return f"ev:task:{task_id}"


def purchase_order_evidence_id(po_id: str) -> str:
    """Return the stable evidence ID for a purchase-order record."""
    return f"ev:po:{po_id}"


def catalog_evidence_id(catalog_id: str, product_id: str) -> str:
    """Return the stable evidence ID for a catalog entry."""
    return f"ev:{catalog_id}:product:{product_id}"


class EvidenceLedger:
    """In-memory evidence store keyed by stable evidence ID."""

    def __init__(self, records: Iterable[EvidenceRecord] = ()) -> None:
        self._records: dict[str, EvidenceRecord] = {}
        for record in records:
            self.add(record)

    def add(self, record: EvidenceRecord) -> EvidenceRecord:
        """Add one record, rejecting duplicate IDs."""
        if record.evidence_id in self._records:
            raise EvidenceValidationError(
                f"duplicate evidence_id {record.evidence_id!r}",
                details={"evidence_id": record.evidence_id},
                code=ErrorCode.DUPLICATE_EVIDENCE,
            )
        self._records[record.evidence_id] = record
        return record

    def get(self, evidence_id: str) -> EvidenceRecord | None:
        """Return a record by ID or ``None``."""
        return self._records.get(evidence_id)

    def require(self, evidence_id: str) -> EvidenceRecord:
        """Return a record by ID or raise a stable evidence error."""
        record = self.get(evidence_id)
        if record is None:
            raise EvidenceValidationError(
                f"evidence_id {evidence_id!r} is not present in the ledger",
                details={"evidence_id": evidence_id},
            )
        return record

    def __len__(self) -> int:
        return len(self._records)

    def __contains__(self, evidence_id: object) -> bool:
        return isinstance(evidence_id, str) and evidence_id in self._records

    @property
    def ids(self) -> set[str]:
        """Return all known evidence IDs."""
        return set(self._records)

    def records(self) -> list[EvidenceRecord]:
        """Return records in stable ID order."""
        return [self._records[key] for key in sorted(self._records)]

    def validate_ref(self, ref: EvidenceRef) -> EvidenceRecord:
        """Validate a reference's existence, locators, and quote against the ledger."""
        record = self.require(ref.evidence_id)
        if ref.document_id != record.document_id:
            raise EvidenceValidationError(
                "evidence reference document_id does not match the ledger record",
                details={
                    "evidence_id": ref.evidence_id,
                    "expected_document_id": record.document_id,
                    "received_document_id": ref.document_id,
                },
                code=ErrorCode.EVIDENCE_LOCATOR_MISMATCH,
            )
        for field in ("page", "table_id", "row_id", "field"):
            expected = getattr(record, field)
            received = getattr(ref, field)
            if received is not None and expected is not None and received != expected:
                raise EvidenceValidationError(
                    f"evidence reference {field} does not match the ledger record",
                    details={
                        "evidence_id": ref.evidence_id,
                        "field": field,
                        "expected": expected,
                        "received": received,
                    },
                    code=ErrorCode.EVIDENCE_LOCATOR_MISMATCH,
                )
        if ref.quote is not None and normalize_text(ref.quote) not in normalize_text(
            record.content
        ):
            raise EvidenceValidationError(
                "evidence quote cannot be matched to supplied content",
                details={"evidence_id": ref.evidence_id, "quote": ref.quote},
                code=ErrorCode.EVIDENCE_QUOTE_MISMATCH,
            )
        return record

    def validate_findings(self, findings: Iterable[Finding]) -> None:
        """Reject findings that cite evidence absent from the ledger."""
        for finding in findings:
            missing = [
                evidence_id for evidence_id in finding.evidence_ids if evidence_id not in self
            ]
            if missing:
                raise EvidenceValidationError(
                    f"finding {finding.finding_id!r} cites unknown evidence",
                    details={
                        "finding_id": finding.finding_id,
                        "missing_evidence_ids": missing,
                    },
                )

    def validate_escalations(self, escalations: Iterable[Escalation]) -> None:
        """Reject escalations that cite evidence absent from the ledger."""
        for escalation in escalations:
            missing = [
                evidence_id for evidence_id in escalation.evidence_ids if evidence_id not in self
            ]
            if missing:
                raise EvidenceValidationError(
                    f"escalation {escalation.escalation_id!r} cites unknown evidence",
                    details={
                        "escalation_id": escalation.escalation_id,
                        "missing_evidence_ids": missing,
                    },
                )

    def validate_contradictions(self, contradictions: Iterable[Contradiction]) -> None:
        """Reject contradictions that cite evidence absent from the ledger."""
        for contradiction in contradictions:
            missing = [
                evidence_id for evidence_id in contradiction.evidence_ids if evidence_id not in self
            ]
            if missing:
                raise EvidenceValidationError(
                    f"contradiction {contradiction.contradiction_id!r} cites unknown evidence",
                    details={
                        "contradiction_id": contradiction.contradiction_id,
                        "missing_evidence_ids": missing,
                    },
                )

    def validate_result(self, result: AgentResult) -> None:
        """Validate every evidence citation in an agent result.

        For Document Intelligence results this also proves each extracted value is
        supported by its cited source text, not merely that an evidence ID exists.
        """
        self.validate_findings(result.findings)
        self.validate_escalations(result.escalations)
        self.validate_contradictions(result.contradictions)
        self._validate_fact_values(result)

    def _validate_fact_values(self, result: AgentResult) -> None:
        if result.agent_name != AgentName.DOCUMENT_INTELLIGENCE:
            return
        # Imported lazily to avoid a module import cycle (fact_validation uses this
        # module for the ledger type).
        from pydantic import ValidationError

        from procureguard.schemas.agents import DocumentIntelligencePayload
        from procureguard.services.fact_validation import validate_extracted_facts

        try:
            payload = DocumentIntelligencePayload.model_validate(result.payload)
        except ValidationError:
            return
        issues = validate_extracted_facts(payload, self)
        if issues:
            raise EvidenceValidationError(
                "extracted fact values are not supported by their cited evidence",
                details={
                    "value_issues": [
                        {"fact_id": fact_id, "reasons": reasons} for fact_id, reasons in issues
                    ]
                },
                code=ErrorCode.EVIDENCE_QUOTE_MISMATCH,
            )


def _record(
    evidence_id: str,
    *,
    document_id: str,
    document_type: str,
    content: str,
    page: int | None = None,
    table_id: str | None = None,
    row_id: str | None = None,
    field: str | None = None,
    quote: str | None = None,
    source_path: str | None = None,
    synthetic: bool = True,
) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=evidence_id,
        document_id=document_id,
        document_type=document_type,
        page=page,
        table_id=table_id,
        row_id=row_id,
        field=field,
        quote=quote,
        content=content,
        source_path=source_path,
        synthetic=synthetic,
        created_at=utc_now(),
    )


def build_pack_evidence(pack: ProcurementPackInput) -> list[EvidenceRecord]:
    """Build missing evidence records deterministically from structured pack data.

    Existing evidence IDs are preserved. Generated IDs are stable so the same pack
    always produces the same ledger.
    """
    generated: list[EvidenceRecord] = []

    for document in pack.documents:
        for page in document.pages:
            generated.append(
                _record(
                    page_evidence_id(document.document_id, page.page_number),
                    document_id=document.document_id,
                    document_type=document.document_type,
                    page=page.page_number,
                    content=page.text,
                    quote=page.text[:500] if page.text else None,
                    source_path=document.source_path,
                    synthetic=document.synthetic,
                )
            )
            for table in page.tables:
                for index, row in enumerate(table.rows, start=1):
                    generated.append(
                        _record(
                            table_row_evidence_id(
                                document.document_id, page.page_number, table.table_id, index
                            ),
                            document_id=document.document_id,
                            document_type=document.document_type,
                            page=page.page_number,
                            table_id=table.table_id,
                            row_id=f"r{index}",
                            content=" | ".join(row),
                            source_path=document.source_path,
                            synthetic=document.synthetic,
                        )
                    )

    for quotation in pack.quotations:
        for line in quotation.line_items:
            generated.append(
                _record(
                    quote_line_evidence_id(quotation.quotation_id, line.line_id),
                    document_id=quotation.quotation_id,
                    document_type="supplier_quotation",
                    row_id=line.line_id,
                    field="unit_price",
                    content=(
                        f"{quotation.quotation_id} line {line.line_id}: {line.description}; "
                        f"quantity={line.quantity}; unit={line.unit}; "
                        f"unit_price={line.unit_price}; included={line.included}"
                    ),
                    synthetic=quotation.synthetic,
                )
            )
        generated.append(
            _record(
                quote_delivery_evidence_id(quotation.quotation_id),
                document_id=quotation.quotation_id,
                document_type="supplier_quotation",
                field="delivery_weeks",
                content=(
                    f"{quotation.quotation_id} delivery_weeks={quotation.delivery_weeks}; "
                    f"issued_date={quotation.issued_date}; currency={quotation.currency}"
                ),
                synthetic=quotation.synthetic,
            )
        )
        generated.append(
            _record(
                quote_freight_evidence_id(quotation.quotation_id),
                document_id=quotation.quotation_id,
                document_type="supplier_quotation",
                field="freight",
                content=(
                    f"{quotation.quotation_id} freight_included={quotation.freight_included}; "
                    f"freight_cost={quotation.freight_cost}"
                ),
                synthetic=quotation.synthetic,
            )
        )
        generated.append(
            _record(
                quote_tax_evidence_id(quotation.quotation_id),
                document_id=quotation.quotation_id,
                document_type="supplier_quotation",
                field="tax",
                content=(
                    f"{quotation.quotation_id} tax_included={quotation.tax_included}; "
                    f"tax_rate={quotation.tax_rate}"
                ),
                synthetic=quotation.synthetic,
            )
        )
        for exclusion in quotation.exclusions:
            generated.append(
                _record(
                    exclusion_evidence_id(quotation.quotation_id, exclusion.exclusion_id),
                    document_id=quotation.quotation_id,
                    document_type="supplier_quotation",
                    row_id=exclusion.exclusion_id,
                    field="estimated_cost",
                    content=(
                        f"{quotation.quotation_id} exclusion {exclusion.exclusion_id}: "
                        f"{exclusion.description}; estimated_cost={exclusion.estimated_cost}"
                    ),
                    synthetic=quotation.synthetic,
                )
            )

    for requirement in pack.technical_requirements:
        generated.append(
            _record(
                requirement_evidence_id(requirement.requirement_id),
                document_id="technical-specification",
                document_type="technical_specification",
                row_id=requirement.requirement_id,
                field="expected_value",
                content=(
                    f"{requirement.requirement_id}: {requirement.statement}; "
                    f"expected_value={requirement.expected_value}; unit={requirement.unit}; "
                    f"tolerance={requirement.tolerance}; "
                    f"standard_reference={requirement.standard_reference}; "
                    f"mandatory={requirement.mandatory}"
                ),
            )
        )

    for submittal in pack.submittals:
        for item in submittal.items:
            generated.append(
                _record(
                    submittal_item_evidence_id(submittal.submittal_id, item.requirement_id),
                    document_id=submittal.submittal_id,
                    document_type="supplier_submittal",
                    row_id=item.requirement_id,
                    field="offered_value",
                    content=(
                        f"{submittal.submittal_id} requirement={item.requirement_id}; "
                        f"offered_value={item.offered_value}; unit={item.unit}; "
                        f"product_code={item.product_code}; manufacturer={item.manufacturer}; "
                        f"documentation_attached={item.documentation_attached}"
                    ),
                    synthetic=submittal.synthetic,
                )
            )

    if pack.schedule is not None:
        for task in pack.schedule.tasks:
            generated.append(
                _record(
                    task_evidence_id(task.task_id),
                    document_id=pack.schedule.schedule_id,
                    document_type="project_schedule",
                    row_id=task.task_id,
                    field="required_on_site_date",
                    content=(
                        f"{task.task_id}: {task.name}; "
                        f"required_on_site_date={task.required_on_site_date}; "
                        f"duration_days={task.duration_days}; "
                        f"requires_equipment={task.requires_equipment}; milestone={task.milestone}"
                    ),
                    synthetic=pack.schedule.synthetic,
                )
            )

    for exclusion in pack.excluded_scope:
        generated.append(
            _record(
                exclusion_evidence_id("excluded-scope", exclusion.exclusion_id),
                document_id="excluded-scope",
                document_type="excluded_scope",
                row_id=exclusion.exclusion_id,
                field="estimated_cost",
                content=(
                    f"excluded_scope {exclusion.exclusion_id}: {exclusion.description}; "
                    f"category={exclusion.category}; estimated_cost={exclusion.estimated_cost}"
                ),
            )
        )

    for purchase_order in pack.purchase_orders:
        generated.append(
            _record(
                purchase_order_evidence_id(purchase_order.po_id),
                document_id=purchase_order.po_id,
                document_type="purchase_order",
                field="total",
                content=(
                    f"{purchase_order.po_id}: supplier_id={purchase_order.supplier_id}; "
                    f"issued_date={purchase_order.issued_date}; status={purchase_order.status}; "
                    f"total={purchase_order.total} {purchase_order.currency}; "
                    f"read_only={purchase_order.read_only}"
                ),
                synthetic=purchase_order.synthetic,
            )
        )

    if pack.catalog is not None:
        for entry in pack.catalog.entries:
            generated.append(
                _record(
                    catalog_evidence_id(pack.catalog.catalog_id, entry.product_id),
                    document_id=pack.catalog.catalog_id,
                    document_type="product_catalog",
                    row_id=entry.product_id,
                    field="attributes",
                    content=(
                        f"{entry.product_id} {entry.manufacturer} {entry.category}: "
                        f"{entry.description}; attributes={entry.attributes}; "
                        f"unit={entry.unit}; reference_price={entry.reference_price} "
                        f"{entry.currency}; synthetic={entry.synthetic}"
                    ),
                    synthetic=entry.synthetic and pack.catalog.synthetic,
                )
            )

    return generated


def normalize_pack(pack: ProcurementPackInput) -> ProcurementPack:
    """Return a pack with a complete, duplicate-free evidence ledger."""
    existing = {record.evidence_id: record for record in getattr(pack, "evidence", [])}
    for record in build_pack_evidence(pack):
        if record.evidence_id in existing:
            continue
        existing[record.evidence_id] = record
    ordered = [existing[key] for key in sorted(existing)]
    EvidenceLedger(ordered)  # validates uniqueness and record shape
    return ProcurementPack(**pack.model_dump(exclude={"evidence"}), evidence=ordered)


def ledger_for_pack(pack: ProcurementPack) -> EvidenceLedger:
    """Return an evidence ledger for a normalized pack."""
    return EvidenceLedger(pack.evidence)


def summarize_ledger(ledger: EvidenceLedger) -> dict[str, Any]:
    """Return non-sensitive ledger counts for diagnostics."""
    return {
        "evidence_count": len(ledger),
        "synthetic_count": sum(1 for r in ledger.records() if r.synthetic),
    }
