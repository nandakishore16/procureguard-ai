"""Document-to-pack extraction, normalization, and reconciliation.

This module turns ingested :class:`~procureguard.schemas.procurement.ProcurementDocument`
records into a validated :class:`~procureguard.schemas.procurement.ProcurementPack`.
Deterministic table/text extraction is the default. An optional, explicitly
requested Gemini path can fill an unstructured quotation that the deterministic
extractor cannot parse; every model value must be quoted from a real page and is
validated before use.

The builder never invents a value. Missing, ambiguous, or contradictory fields
become explicit :class:`ExtractionIssue` records. Material gaps set the build status
to ``insufficient_evidence`` and are carried into pack metadata so governance fails
closed. Field-level provenance (document/page/table/row/quote) is retained for every
extracted value.
"""

from __future__ import annotations

import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import Field, ValidationError

from procureguard.config import Settings, get_settings
from procureguard.core.errors import (
    ModelNotConfiguredError,
    ModelOutputInvalidError,
    ModelRequestError,
)
from procureguard.observability.telemetry import Stopwatch, model_telemetry
from procureguard.schemas.agents import FactType
from procureguard.schemas.common import Severity, StrictModel, ValidationOutcome
from procureguard.schemas.procurement import (
    DocumentTable,
    ProcurementDocument,
    ProcurementPack,
    ProcurementPackInput,
    ProductCatalog,
    ProductCatalogEntry,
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
from procureguard.services.evidence import (
    catalog_evidence_id,
    exclusion_evidence_id,
    normalize_pack,
    page_evidence_id,
    quote_delivery_evidence_id,
    quote_freight_evidence_id,
    quote_line_evidence_id,
    quote_tax_evidence_id,
    requirement_evidence_id,
    submittal_item_evidence_id,
    table_row_evidence_id,
    task_evidence_id,
)
from procureguard.services.fact_validation import value_supported_by_text
from procureguard.services.gemini import GeminiStructuredExtractor, StructuredExtractor

PROMPT_VERSION = "pack-extract-v1.0"

_QUOTATION_SYSTEM = (
    "You extract a supplier quotation from supplied text only. Return only values "
    "that appear verbatim in a quoted sentence from the supplied page. Every field "
    "must include the page number and an exact quote. Omit a field rather than "
    "guessing. Never invent supplier names, identifiers, prices, dates, units, or "
    "terms. Prices must be unit prices, not extended totals."
)

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%B %d, %Y",
)
_DATE_TOKEN = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
    r"\d{1,2}[- ](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[- ]\d{2,4})\b",
    re.IGNORECASE,
)

_UNIT_SYNONYMS = {
    "ea": "ea",
    "each": "ea",
    "unit": "ea",
    "units": "ea",
    "pcs": "ea",
    "piece": "ea",
    "pieces": "ea",
    "lot": "lot",
    "lots": "lot",
    "set": "set",
    "sets": "set",
    "kg": "kg",
    "kgs": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "g": "g",
    "gram": "g",
    "grams": "g",
    "m": "m",
    "meter": "m",
    "meters": "m",
    "metre": "m",
    "metres": "m",
    "m2": "m2",
    "sqm": "m2",
    "m3": "m3",
    "cbm": "m3",
    "mm": "mm",
    "cm": "cm",
    "kva": "kVA",
    "kw": "kW",
    "a": "A",
    "v": "V",
    "hr": "hr",
    "hrs": "hr",
    "hour": "hr",
    "hours": "hr",
    "wk": "week",
    "wks": "week",
    "week": "week",
    "weeks": "week",
    "mo": "month",
    "month": "month",
    "months": "month",
    "day": "day",
    "days": "day",
    "percent": "percent",
    "%": "percent",
}

_HEADER_ALIASES: dict[str, str] = {
    "supplier": "supplier_name",
    "suppliername": "supplier_name",
    "vendor": "supplier_name",
    "vendorname": "supplier_name",
    "supplierid": "supplier_id",
    "vendorid": "supplier_id",
    "quotation": "quotation_id",
    "quotationid": "quotation_id",
    "quote": "quotation_id",
    "quoteid": "quotation_id",
    "qid": "quotation_id",
    "bid": "quotation_id",
    "bidid": "quotation_id",
    "line": "line_id",
    "lineid": "line_id",
    "lineitem": "line_id",
    "lineitemid": "line_id",
    "item": "line_id",
    "itemid": "line_id",
    "description": "description",
    "itemdescription": "description",
    "product": "product_code",
    "productcode": "product_code",
    "productid": "product_code",
    "sku": "product_code",
    "model": "product_code",
    "quantity": "quantity",
    "qty": "quantity",
    "unit": "unit",
    "uom": "unit",
    "unitofmeasure": "unit",
    "unitprice": "unit_price",
    "price": "unit_price",
    "unitcost": "unit_price",
    "currency": "currency",
    "ccy": "currency",
    "issueddate": "issued_date",
    "issued": "issued_date",
    "date": "issued_date",
    "validuntil": "valid_until",
    "validto": "valid_until",
    "expiry": "valid_until",
    "expirydate": "valid_until",
    "deliveryweeks": "delivery_weeks",
    "leadtimeweeks": "delivery_weeks",
    "leadtime": "delivery_weeks",
    "delivery": "delivery_weeks",
    "taxrate": "tax_rate",
    "tax": "tax_rate",
    "vat": "tax_rate",
    "taxincluded": "tax_included",
    "freight": "freight_cost",
    "freightcost": "freight_cost",
    "shipping": "freight_cost",
    "freightincluded": "freight_included",
    "included": "included",
    "notes": "notes",
    "note": "notes",
    "requirement": "requirement_id",
    "requirementid": "requirement_id",
    "offered": "offered_value",
    "offeredvalue": "offered_value",
    "manufacturer": "manufacturer",
    "documentationattached": "documentation_attached",
    "documentation": "documentation_attached",
    "submittalid": "submittal_id",
    "submitteddate": "submitted_date",
    "task": "task_id",
    "taskid": "task_id",
    "taskname": "name",
    "name": "name",
    "requiredonsitedate": "required_on_site_date",
    "requireddate": "required_on_site_date",
    "durationdays": "duration_days",
    "duration": "duration_days",
    "requiresequipment": "requires_equipment",
    "milestone": "milestone",
    "dependency": "dependency_id",
    "dependencyid": "dependency_id",
    "predecessor": "predecessor_id",
    "predecessorid": "predecessor_id",
    "successor": "successor_id",
    "successorid": "successor_id",
    "lag": "lag_days",
    "lagdays": "lag_days",
    "exclusion": "exclusion_id",
    "exclusionid": "exclusion_id",
    "category": "category",
    "estimatedcost": "estimated_cost",
    "catalog": "catalog_id",
    "catalogid": "catalog_id",
    "referenceprice": "reference_price",
    "standard": "standard",
    "tolerance": "tolerance",
    "expectedvalue": "expected_value",
    "mandatory": "mandatory",
    "statement": "statement",
    "submittal": "submittal_id",
}

_MIN_CATEGORY_HINTS = ("rating", "efficiency", "warranty")
_MAX_CATEGORY_HINTS = ("transfer_time", "delivery", "lead_time")


class ExtractionIssue(StrictModel):
    """A missing, ambiguous, conflicting, or unsupported extraction finding."""

    code: str = Field(min_length=1)
    severity: Severity = Severity.HIGH
    blocking: bool = True
    message: str = Field(min_length=1)
    document_id: str | None = None
    subject_id: str | None = None
    field: str | None = None
    missing: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class ProvenanceRecord(StrictModel):
    """Field-level provenance for one extracted value."""

    entity_type: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    field: str = Field(min_length=1)
    value: str = ""
    document_id: str
    page: int = Field(ge=1)
    table_id: str | None = None
    row_id: str | None = None
    quote: str | None = None
    evidence_id: str = Field(min_length=1)


class PackBuildResult(StrictModel):
    """Outcome of building a procurement pack from documents."""

    status: Literal["ok", "insufficient_evidence"]
    pack: ProcurementPack
    issues: list[ExtractionIssue] = Field(default_factory=list)
    provenance: list[ProvenanceRecord] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)


class ModelFieldValue(StrictModel):
    """One model-extracted value with its exact source quote."""

    value: str = Field(min_length=1)
    page: int = Field(ge=1)
    quote: str = Field(min_length=1)


class ModelQuotationLine(StrictModel):
    """Model-extracted quotation line. Missing fields stay absent."""

    description: ModelFieldValue
    product_code: ModelFieldValue | None = None
    quantity: ModelFieldValue
    unit: ModelFieldValue
    unit_price: ModelFieldValue | None = None


class ModelQuotation(StrictModel):
    """Model-extracted unstructured quotation."""

    supplier_name: ModelFieldValue
    quotation_id: ModelFieldValue
    supplier_id: ModelFieldValue | None = None
    currency: ModelFieldValue | None = None
    issued_date: ModelFieldValue | None = None
    delivery_weeks: ModelFieldValue | None = None
    lines: list[ModelQuotationLine] = Field(default_factory=list)


class ModelQuotationPayload(StrictModel):
    """Structured-output schema requested for one unstructured quotation."""

    quotation: ModelQuotation | None = None


@dataclass
class _State:
    """Mutable extraction state used before final schema construction."""

    issues: list[ExtractionIssue] = field(default_factory=list)
    provenance: list[ProvenanceRecord] = field(default_factory=list)
    quotations: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)
    rfq: dict[str, Any] | None = None
    requirements: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)
    submittals: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)
    schedule_tasks: OrderedDict[str, dict[str, Any]] = field(default_factory=OrderedDict)
    schedule_dependencies: list[dict[str, Any]] = field(default_factory=list)
    schedule_id: str | None = None
    project_start: date | None = None
    project_finish_target: date | None = None
    pack_exclusions: list[dict[str, Any]] = field(default_factory=list)
    catalog_entries: list[dict[str, Any]] = field(default_factory=list)
    catalog_id: str | None = None
    derived_identifiers: list[str] = field(default_factory=list)
    model_attempted: bool = False
    model_calls: int = 0
    model_succeeded: bool = False
    model_failed: bool = False
    model_records: list[Any] = field(default_factory=list)
    model_notes: list[str] = field(default_factory=list)
    documents_seen: list[str] = field(default_factory=list)

    def issue(
        self,
        code: str,
        message: str,
        *,
        severity: Severity = Severity.HIGH,
        blocking: bool = True,
        document_id: str | None = None,
        subject_id: str | None = None,
        field_name: str | None = None,
        missing: list[str] | None = None,
        evidence_ids: list[str] | None = None,
    ) -> None:
        self.issues.append(
            ExtractionIssue(
                code=code,
                severity=severity,
                blocking=blocking,
                message=message,
                document_id=document_id,
                subject_id=subject_id,
                field=field_name,
                missing=missing or [],
                evidence_ids=evidence_ids or [],
            )
        )

    def proof(
        self,
        *,
        entity_type: str,
        entity_id: str,
        field_name: str,
        value: Any,
        document: ProcurementDocument,
        page: int,
        evidence_id: str,
        quote: str | None = None,
        table_id: str | None = None,
        row_id: str | None = None,
    ) -> None:
        self.provenance.append(
            ProvenanceRecord(
                entity_type=entity_type,
                entity_id=entity_id,
                field=field_name,
                value="" if value is None else str(value),
                document_id=document.document_id,
                page=page,
                table_id=table_id,
                row_id=row_id,
                quote=quote,
                evidence_id=evidence_id,
            )
        )


def _canonical_header(name: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "", str(name).casefold())
    return _HEADER_ALIASES.get(key, key)


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _clean_code(value: Any) -> str:
    """Remove sentence punctuation from a supplied product or document code."""
    return re.sub(r"[.,;:]+$", "", _clean(value))


def _parse_decimal(value: Any) -> Decimal | None:
    text = _clean(value)
    if not text:
        return None
    text = re.sub(r"(?i)\b(?:usd|eur|gbp|inr|aed|sar)\b", "", text)
    text = text.replace("$", "").replace(",", "").replace("%", "").strip()
    if not re.fullmatch(r"[-+]?[0-9]+(?:\.[0-9]+)?", text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _parse_int(value: Any) -> int | None:
    number = _parse_decimal(value)
    if number is None:
        return None
    try:
        return int(number)
    except (InvalidOperation, ValueError):
        return None


def _parse_rate(value: Any) -> Decimal | None:
    text = _clean(value)
    if not text:
        return None
    is_percent = "%" in text or "percent" in text.casefold()
    text = re.sub(r"(?i)\bpercent\b|%", "", text).strip()
    number = _parse_decimal(text)
    if number is None:
        return None
    if is_percent:
        return number / Decimal("100")
    return number


def _parse_bool(value: Any, *, default: bool = False) -> bool:
    text = _clean(value).casefold()
    if not text:
        return default
    if text in {"true", "yes", "y", "1", "included", "attached"}:
        return True
    if text in {"false", "no", "n", "0", "excluded", "not attached"}:
        return False
    return default


def _parse_date(value: Any) -> date | None:
    text = _clean(value)
    if not text:
        return None
    match = _DATE_TOKEN.search(text)
    candidate = match.group(1) if match else text
    candidate = candidate.strip().replace(",", "")
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def _normalize_unit(value: str) -> str:
    text = _clean(value)
    if not text:
        return ""
    return _UNIT_SYNONYMS.get(text.casefold().rstrip("."), text)


def _normalize_name(value: str) -> str:
    return re.sub(r"\s+", " ", _clean(value)).casefold()


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", _clean(value).casefold()).strip("-")
    return cleaned or "item"


def _quote_line_id(supplied: str, index: int) -> str:
    text = _clean(supplied)
    if text:
        return text
    return f"L{index}"


def _record_value(
    state: _State,
    *,
    entity_type: str,
    entity_id: str,
    field_name: str,
    value: Any,
    document: ProcurementDocument,
    page: int,
    evidence_id: str,
    quote: str | None = None,
    table_id: str | None = None,
    row_id: str | None = None,
) -> None:
    if table_id is None and (quote or value):
        needle = str(quote or value).strip()
        for source_page in document.pages:
            if needle and needle in source_page.text:
                page = source_page.page_number
                evidence_id = page_evidence_id(document.document_id, page)
                quote = needle
                break
    state.proof(
        entity_type=entity_type,
        entity_id=entity_id,
        field_name=field_name,
        value=value,
        document=document,
        page=page,
        evidence_id=evidence_id,
        quote=quote,
        table_id=table_id,
        row_id=row_id,
    )


def _table_records(
    table: DocumentTable,
) -> list[dict[str, str]]:
    headers = [_canonical_header(header) for header in table.headers]
    records: list[dict[str, str]] = []
    for row in table.rows:
        record = {
            header: _clean(row[index]) if index < len(row) else ""
            for index, header in enumerate(headers)
            if header
        }
        if any(value for value in record.values()):
            records.append(record)
    return records


def _page_text(document: ProcurementDocument) -> str:
    return "\n".join(page.text for page in document.pages)


def _detect_document_type(document: ProcurementDocument) -> str:
    declared = _clean(document.document_type).casefold()
    if declared and declared not in {"unknown", "document"}:
        return declared
    text = _page_text(document).casefold()
    title = document.title.casefold()
    if "request for quotation" in text or re.search(r"\brfq\b", text):
        return "rfq"
    if "supplier quotation" in text or "quotation:" in text or "quote" in title:
        return "supplier_quotation"
    if "submittal" in text or "submittal" in title:
        return "supplier_submittal"
    if re.search(r"\b(rq|req)-[0-9]+", text) or "technical specification" in text:
        return "technical_specification"
    if "schedule" in text or "dependency" in text:
        return "project_schedule"
    if "catalog" in text or "catalogue" in text:
        return "product_catalog"
    if "exclusion" in text or "excluded scope" in text:
        return "excluded_scope"
    return "unknown"


# ---------------------------------------------------------------------------
# Table extraction
# ---------------------------------------------------------------------------


def _merge_quotation_fields(
    state: _State,
    document: ProcurementDocument,
    record: dict[str, str],
    page: int,
    table: DocumentTable,
    row_index: int,
    evidence_id: str,
) -> None:
    supplier_name = record.get("supplier_name", "")
    quotation_id = record.get("quotation_id", "")
    if not supplier_name and not quotation_id:
        return
    key = quotation_id or f"{supplier_name}:{record.get('issued_date', '')}"
    existing = state.quotations.get(key)
    if existing is None:
        existing = {
            "quotation_id": quotation_id,
            "supplier_id": record.get("supplier_id", ""),
            "supplier_name": supplier_name,
            "currency": record.get("currency", ""),
            "issued_date": record.get("issued_date", ""),
            "valid_until": record.get("valid_until", ""),
            "delivery_weeks": record.get("delivery_weeks", ""),
            "tax_rate": record.get("tax_rate", ""),
            "tax_included": record.get("tax_included", ""),
            "freight_cost": record.get("freight_cost", ""),
            "freight_included": record.get("freight_included", ""),
            "lines": [],
            "exclusions": [],
            "document_id": document.document_id,
        }
        state.quotations[key] = existing
    else:
        for field_name in (
            "supplier_id",
            "supplier_name",
            "currency",
            "issued_date",
            "valid_until",
            "delivery_weeks",
            "tax_rate",
            "tax_included",
            "freight_cost",
            "freight_included",
        ):
            original, incoming = existing.get(field_name), record.get(field_name)
            if incoming and not original:
                existing[field_name] = incoming
            elif incoming and _clean(original).casefold() != _clean(incoming).casefold():
                state.issue(
                    "contradictory_documents",
                    f"Quotation {key} has conflicting {field_name} values.",
                    document_id=document.document_id,
                    subject_id=key,
                    field_name=field_name,
                    missing=[f"confirmed {field_name} for {key}"],
                    evidence_ids=[evidence_id],
                )

    entity_id = quotation_id or supplier_name
    for field_name in (
        "supplier_id",
        "supplier_name",
        "currency",
        "issued_date",
        "valid_until",
        "delivery_weeks",
        "tax_rate",
        "tax_included",
        "freight_cost",
        "freight_included",
    ):
        if record.get(field_name):
            _record_value(
                state,
                entity_type="quotation",
                entity_id=entity_id,
                field_name=field_name,
                value=record[field_name],
                document=document,
                page=page,
                evidence_id=evidence_id,
                quote=" | ".join(table.headers) + " || " + " | ".join(table.rows[row_index - 1])
                if row_index - 1 < len(table.rows)
                else None,
                table_id=table.table_id,
                row_id=f"r{row_index}",
            )

    description = record.get("description", "")
    quantity = _parse_decimal(record.get("quantity"))
    unit = record.get("unit", "")
    unit_price_text = record.get("unit_price", "")
    price_pending = any(
        token in unit_price_text.casefold() for token in ("pending", "tbd", "not quoted", "n/a")
    )
    unit_price = None if price_pending else _parse_decimal(unit_price_text)
    if description or quantity is not None or unit_price is not None or price_pending:
        line_index = len(existing["lines"]) + 1
        line_id = _quote_line_id(record.get("line_id", ""), line_index)
        line = {
            "line_id": line_id,
            "description": description or record.get("product_code", "") or line_id,
            "product_code": _clean_code(record.get("product_code", "")),
            "quantity": quantity,
            "unit": _normalize_unit(unit),
            "unit_price": unit_price,
            "included": _parse_bool(record.get("included", ""), default=True),
            "notes": [record["notes"]] if record.get("notes") else [],
        }
        existing["lines"].append(line)
        if quantity is None:
            state.issue(
                "missing_quantity",
                f"Quotation {entity_id} line {line_id} has no readable quantity.",
                document_id=document.document_id,
                subject_id=f"{entity_id}:{line_id}",
                field_name="quantity",
                missing=[f"quantity for {entity_id}/{line_id}"],
                evidence_ids=[evidence_id],
            )
        if not unit:
            state.issue(
                "missing_field",
                f"Quotation {entity_id} line {line_id} has no unit of measure.",
                document_id=document.document_id,
                subject_id=f"{entity_id}:{line_id}",
                field_name="unit",
                missing=[f"unit for {entity_id}/{line_id}"],
                evidence_ids=[evidence_id],
            )
        if price_pending or (not unit_price_text and line["included"]):
            state.issue(
                "missing_price",
                f"Quotation {entity_id} line {line_id} has no unit price; none was invented.",
                document_id=document.document_id,
                subject_id=f"{entity_id}:{line_id}",
                field_name="unit_price",
                missing=[f"unit price for {entity_id}/{line_id}"],
                evidence_ids=[evidence_id],
            )
        _record_value(
            state,
            entity_type="quotation_line",
            entity_id=f"{entity_id}:{line_id}",
            field_name="line",
            value=(
                f"description={line['description']}; product={line['product_code']}; "
                f"quantity={quantity}; unit={line['unit']}; unit_price={unit_price}"
            ),
            document=document,
            page=page,
            evidence_id=evidence_id,
            table_id=table.table_id,
            row_id=f"r{row_index}",
        )


def _extract_quotation_table(
    state: _State, document: ProcurementDocument, page_number: int, table: DocumentTable
) -> bool:
    records = _table_records(table)
    if not records:
        return False
    keys = set(records[0])
    if not ({"supplier_name", "quotation_id"} & keys):
        return False
    if not ({"unit_price", "quantity", "description", "line_id"} & keys):
        return False
    for row_index, record in enumerate(records, start=1):
        evidence_id = table_row_evidence_id(
            document.document_id, page_number, table.table_id, row_index
        )
        _merge_quotation_fields(state, document, record, page_number, table, row_index, evidence_id)
    return True


def _extract_requirement_table(
    state: _State, document: ProcurementDocument, page_number: int, table: DocumentTable
) -> bool:
    records = _table_records(table)
    if not records:
        return False
    keys = set(records[0])
    if "requirement_id" not in keys or not ({"statement", "expected_value", "category"} & keys):
        return False
    for row_index, record in enumerate(records, start=1):
        requirement_id = record.get("requirement_id", "")
        statement = record.get("statement", "") or record.get("description", "")
        if not requirement_id or not statement:
            continue
        evidence_id = table_row_evidence_id(
            document.document_id, page_number, table.table_id, row_index
        )
        expected_value = record.get("expected_value", "")
        unit = record.get("unit", "")
        if expected_value:
            expected_value, unit = _split_expected(expected_value, unit)
        requirement = {
            "requirement_id": requirement_id,
            "category": record.get("category", "") or _infer_category(statement),
            "statement": statement,
            "mandatory": _parse_bool(record.get("mandatory", ""), default=True),
            "expected_value": expected_value or None,
            "unit": unit or None,
            "tolerance": record.get("tolerance", "") or _tolerance(statement),
            "standard_reference": record.get("standard", "") or None,
        }
        state.requirements[requirement_id] = requirement
        _record_value(
            state,
            entity_type="requirement",
            entity_id=requirement_id,
            field_name="statement",
            value=statement,
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            table_id=table.table_id,
            row_id=f"r{row_index}",
        )
    return True


def _extract_submittal_table(
    state: _State, document: ProcurementDocument, page_number: int, table: DocumentTable
) -> bool:
    records = _table_records(table)
    if not records:
        return False
    keys = set(records[0])
    if "requirement_id" not in keys or not ({"offered_value", "supplier_id"} & keys):
        return False
    for row_index, record in enumerate(records, start=1):
        supplier_id = record.get("supplier_id", "")
        quotation_id = record.get("quotation_id", "")
        requirement_id = record.get("requirement_id", "")
        if not supplier_id or not requirement_id:
            continue
        submittal_key = record.get("submittal_id", "") or f"SUB-{supplier_id}"
        submittal = state.submittals.get(submittal_key)
        if submittal is None:
            submittal = {
                "submittal_id": submittal_key,
                "supplier_id": supplier_id,
                "quotation_id": quotation_id,
                "submitted_date": record.get("submitted_date", ""),
                "items": [],
            }
            state.submittals[submittal_key] = submittal
        evidence_id = table_row_evidence_id(
            document.document_id, page_number, table.table_id, row_index
        )
        submittal["items"].append(
            {
                "requirement_id": requirement_id,
                "offered_value": record.get("offered_value", "") or record.get("value", ""),
                "unit": record.get("unit", "") or None,
                "product_code": _clean_code(record.get("product_code", "")) or None,
                "manufacturer": record.get("manufacturer", "") or None,
                "documentation_attached": _parse_bool(
                    record.get("documentation_attached", ""), default=False
                ),
                "notes": [],
            }
        )
        _record_value(
            state,
            entity_type="submittal_item",
            entity_id=f"{submittal_key}:{requirement_id}",
            field_name="offered_value",
            value=record.get("offered_value", ""),
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            table_id=table.table_id,
            row_id=f"r{row_index}",
        )
    return True


def _extract_schedule_table(
    state: _State, document: ProcurementDocument, page_number: int, table: DocumentTable
) -> bool:
    records = _table_records(table)
    if not records:
        return False
    keys = set(records[0])
    if {"predecessor_id", "successor_id"} & keys:
        for row_index, record in enumerate(records, start=1):
            predecessor = record.get("predecessor_id", "")
            successor = record.get("successor_id", "")
            if not predecessor or not successor:
                continue
            dependency_id = (
                record.get("dependency_id", "") or f"D{len(state.schedule_dependencies) + 1}"
            )
            state.schedule_dependencies.append(
                {
                    "dependency_id": dependency_id,
                    "predecessor_id": predecessor,
                    "successor_id": successor,
                    "lag_days": _parse_int(record.get("lag_days")) or 0,
                }
            )
            _record_value(
                state,
                entity_type="schedule_dependency",
                entity_id=dependency_id,
                field_name="dependency",
                value=f"{predecessor}->{successor} lag={record.get('lag_days', '0')}",
                document=document,
                page=page_number,
                evidence_id=table_row_evidence_id(
                    document.document_id, page_number, table.table_id, row_index
                ),
                table_id=table.table_id,
                row_id=f"r{row_index}",
            )
        state.schedule_id = state.schedule_id or f"SCH-{_slug(document.document_id)}"
        return True
    if "task_id" not in keys:
        return False
    for row_index, record in enumerate(records, start=1):
        task_id = record.get("task_id", "")
        if not task_id:
            continue
        evidence_id = table_row_evidence_id(
            document.document_id, page_number, table.table_id, row_index
        )
        state.schedule_tasks[task_id] = {
            "task_id": task_id,
            "name": record.get("name", "") or task_id,
            "required_on_site_date": record.get("required_on_site_date", ""),
            "duration_days": _parse_int(record.get("duration_days")) or 0,
            "requires_equipment": _parse_bool(record.get("requires_equipment", ""), default=False),
            "milestone": _parse_bool(record.get("milestone", ""), default=False),
        }
        _record_value(
            state,
            entity_type="schedule_task",
            entity_id=task_id,
            field_name="task",
            value=(
                f"{record.get('name', task_id)} required={record.get('required_on_site_date', '')} "
                f"duration={record.get('duration_days', '')}"
            ),
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            table_id=table.table_id,
            row_id=f"r{row_index}",
        )
    state.schedule_id = state.schedule_id or f"SCH-{_slug(document.document_id)}"
    return True


def _extract_exclusion_table(
    state: _State, document: ProcurementDocument, page_number: int, table: DocumentTable
) -> bool:
    records = _table_records(table)
    if not records:
        return False
    keys = set(records[0])
    if "exclusion_id" not in keys or "description" not in keys:
        return False
    for row_index, record in enumerate(records, start=1):
        exclusion_id = record.get("exclusion_id", "") or f"EX-{row_index}"
        exclusion = {
            "exclusion_id": exclusion_id,
            "description": record.get("description", ""),
            "category": record.get("category", "") or "general",
            "estimated_cost": _parse_decimal(record.get("estimated_cost")),
            "quotation_id": record.get("quotation_id", ""),
        }
        evidence_id = table_row_evidence_id(
            document.document_id, page_number, table.table_id, row_index
        )
        if exclusion["quotation_id"] and exclusion["quotation_id"] in state.quotations:
            state.quotations[exclusion["quotation_id"]].setdefault("exclusions", []).append(
                exclusion
            )
        else:
            state.pack_exclusions.append(exclusion)
        if exclusion["estimated_cost"] is None:
            state.issue(
                "missing_price",
                f"Exclusion {exclusion_id} has no estimated cost; it cannot be added to the "
                "landed total without inventing a value.",
                document_id=document.document_id,
                subject_id=exclusion.get("quotation_id") or exclusion_id,
                field_name="estimated_cost",
                missing=[f"cost for exclusion {exclusion_id}"],
                evidence_ids=[evidence_id],
            )
        _record_value(
            state,
            entity_type="exclusion",
            entity_id=exclusion_id,
            field_name="description",
            value=exclusion["description"],
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            table_id=table.table_id,
            row_id=f"r{row_index}",
        )
    return True


def _extract_catalog_table(
    state: _State, document: ProcurementDocument, page_number: int, table: DocumentTable
) -> bool:
    records = _table_records(table)
    if not records:
        return False
    keys = set(records[0])
    if "product_code" not in keys or "description" not in keys:
        return False
    for row_index, record in enumerate(records, start=1):
        product_id = _clean_code(record.get("product_code", ""))
        if not product_id:
            continue
        attributes = {
            key: record[key]
            for key in (
                "rating",
                "rating_kva",
                "efficiency_percent",
                "transfer_ms",
                "impedance_percent",
                "voltage_kv",
                "standard",
                "topology",
                "type",
            )
            if record.get(key)
        }
        state.catalog_entries.append(
            {
                "catalog_id": record.get("catalog_id", "")
                or state.catalog_id
                or document.document_id,
                "product_id": product_id,
                "manufacturer": record.get("manufacturer", "") or "unknown",
                "category": record.get("category", "") or "general",
                "description": record.get("description", ""),
                "attributes": attributes,
                "unit": _normalize_unit(record.get("unit", "")) or "ea",
                "reference_price": _parse_decimal(record.get("reference_price")),
                "currency": record.get("currency", "") or "USD",
                "synthetic": document.synthetic,
            }
        )
        state.catalog_id = state.catalog_id or record.get("catalog_id", "") or document.document_id
        _record_value(
            state,
            entity_type="catalog_entry",
            entity_id=product_id,
            field_name="description",
            value=record.get("description", ""),
            document=document,
            page=page_number,
            evidence_id=table_row_evidence_id(
                document.document_id, page_number, table.table_id, row_index
            ),
            table_id=table.table_id,
            row_id=f"r{row_index}",
        )
    return True


def _extract_rfq_table(
    state: _State, document: ProcurementDocument, page_number: int, table: DocumentTable
) -> bool:
    records = _table_records(table)
    if not records:
        return False
    keys = set(records[0])
    if not ({"description", "quantity", "unit"} <= keys):
        return False
    text = _page_text(document)
    rfq_id = _rfq_id_from_text(text) or f"RFQ-{_slug(document.document_id)}"
    state.rfq = state.rfq or {
        "rfq_id": rfq_id,
        "project_name": _match_line(text, r"(?im)^\s*Project:\s*(.+)$") or document.title,
        "issued_date": _match_line(text, r"(?im)^\s*Issued date:\s*(.+)$"),
        "required_on_site_date": _match_line(text, r"(?im)^\s*Required on site date:\s*(.+)$"),
        "currency": _match_line(text, r"(?im)^\s*Currency:\s*([A-Z]{3})"),
        "lines": [],
        "notes": [],
    }
    for row_index, record in enumerate(records, start=1):
        line_id = record.get("line_id", "") or f"L{len(state.rfq['lines']) + 1}"
        quantity = _parse_decimal(record.get("quantity"))
        if quantity is None:
            state.issue(
                "missing_quantity",
                f"RFQ line {line_id} has no readable quantity.",
                document_id=document.document_id,
                subject_id=line_id,
                field_name="quantity",
                missing=[f"quantity for RFQ line {line_id}"],
                evidence_ids=[
                    table_row_evidence_id(
                        document.document_id, page_number, table.table_id, row_index
                    )
                ],
            )
            continue
        state.rfq["lines"].append(
            {
                "line_id": line_id,
                "description": record.get("description", "") or line_id,
                "quantity": quantity,
                "unit": _normalize_unit(record.get("unit", "")),
                "product_code": _clean_code(record.get("product_code", "")) or None,
                "required_specs": [],
            }
        )
        _record_value(
            state,
            entity_type="rfq_line",
            entity_id=line_id,
            field_name="line",
            value=(
                f"{record.get('description', '')} quantity={quantity} "
                f"unit={record.get('unit', '')} product={record.get('product_code', '')}"
            ),
            document=document,
            page=page_number,
            evidence_id=table_row_evidence_id(
                document.document_id, page_number, table.table_id, row_index
            ),
            table_id=table.table_id,
            row_id=f"r{row_index}",
        )
    return True


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------


def _match_line(text: str, pattern: str) -> str:
    match = re.search(pattern, text)
    return _clean(match.group(1)) if match else ""


def _rfq_id_from_text(text: str) -> str:
    match = re.search(r"(?i)\bRFQ[-\s]?([A-Z0-9][A-Z0-9._-]*)\b", text)
    if match:
        return match.group(0).strip()
    match = re.search(r"(?im)^\s*Request for Quotation\s*[:#-]?\s*(\S+)", text)
    return _clean(match.group(1)) if match else ""


def _split_expected(expected: str, unit: str = "") -> tuple[str, str]:
    text = _clean(expected)
    match = re.match(r"^([-+]?[0-9]+(?:\.[0-9]+)?)\s*([A-Za-z%]+)?$", text)
    if match:
        return match.group(1), (unit or match.group(2) or "")
    return text, unit


def _tolerance(statement: str) -> str | None:
    match = re.search(r"(?i)\btolerance\s*(?:of\s*)?([0-9]+(?:\.[0-9]+)?)", statement)
    return match.group(1) if match else None


def _infer_category(statement: str) -> str:
    text = statement.casefold()
    if "ups" in text and "rating" in text:
        return "ups_rating"
    if "efficiency" in text:
        return "ups_efficiency"
    if "transfer time" in text:
        return "ats_transfer_time"
    if "impedance" in text:
        return "transformer_impedance"
    if "transformer" in text and "rating" in text:
        return "transformer_rating"
    if "lead time" in text or "delivery" in text:
        return "delivery_lead_time"
    if "warranty" in text:
        return "warranty"
    if re.search(r"\b(ul|ibc|ieee|nec)\b", text):
        return "standard"
    return "general"


def _quotation_from_text(state: _State, document: ProcurementDocument) -> bool:
    text = _page_text(document)
    supplier_name = _match_line(text, r"(?im)^\s*Supplier(?: name)?:\s*(.+)$")
    quotation_id = _match_line(text, r"(?im)^\s*Quotation(?: ID)?:\s*(\S+)")
    if not supplier_name and not quotation_id:
        return False
    supplier_id = _match_line(text, r"(?im)^\s*Supplier ID:\s*(\S+)")
    key = quotation_id or f"{supplier_name}:{_match_line(text, r'(?im)^\s*Issued date:\s*(.+)$')}"
    quotation = state.quotations.get(key)
    if quotation is not None and quotation["document_id"] != document.document_id:
        state.issue(
            "contradictory_documents",
            f"Quotation {key} occurs in multiple documents. Confirm the controlling version.",
            document_id=document.document_id,
            subject_id=key,
            field_name="quotation_id",
            missing=[f"controlling version of {key}"],
            evidence_ids=[page_evidence_id(document.document_id, document.pages[0].page_number)],
        )
        return True
    if quotation is None:
        quotation = {
            "quotation_id": quotation_id,
            "supplier_id": supplier_id,
            "supplier_name": supplier_name,
            "currency": _match_line(text, r"(?im)^\s*Currency:\s*([A-Z]{3})"),
            "issued_date": _match_line(text, r"(?im)^\s*Issued date:\s*(.+)$"),
            "valid_until": _match_line(text, r"(?im)^\s*Valid until:\s*(.+)$"),
            "delivery_weeks": _match_line(text, r"(?im)^\s*Delivery:\s*(\d+)\s*weeks?"),
            "tax_rate": _match_line(text, r"(?im)^\s*(?:Tax|VAT)(?: rate)?:\s*(.+)$"),
            "tax_included": "yes" if re.search(r"(?i)\btax included\b", text) else "",
            "freight_cost": "",
            "freight_included": "yes" if re.search(r"(?i)\bfreight included\b", text) else "",
            "lines": [],
            "exclusions": [],
            "document_id": document.document_id,
        }
        state.quotations[key] = quotation
    if re.search(r"(?i)\bfreight(?: cost)?\s*[:=]\s*(?:USD\s*)?\$?\s*[0-9]", text):
        quotation["freight_cost"] = _match_line(text, r"(?im)^\s*Freight(?: cost)?\s*[:=]\s*(.+)$")
        quotation["freight_included"] = "no"

    entity_id = quotation_id or supplier_name
    page_number = document.pages[0].page_number if document.pages else 1
    evidence_id = page_evidence_id(document.document_id, page_number)
    headers = {
        "supplier_id": r"Supplier ID",
        "supplier_name": r"Supplier(?: name)?",
        "currency": r"Currency",
        "issued_date": r"Issued date",
        "valid_until": r"Valid until",
        "delivery_weeks": r"Delivery",
        "tax_rate": r"(?:Tax|VAT)(?: rate)?",
        "freight_cost": r"Freight(?: cost)?",
    }
    for field_name in (
        "supplier_id",
        "supplier_name",
        "currency",
        "issued_date",
        "valid_until",
        "delivery_weeks",
        "tax_rate",
        "tax_included",
        "freight_cost",
        "freight_included",
    ):
        if quotation.get(field_name):
            label = headers.get(field_name)
            match = re.search(
                rf"(?im)^[ \t]*{label}:[ \t]*[^\n]+$"
                if label
                else rf"(?i)\b{field_name.replace('_', ' ')}\b",
                text,
            )
            _record_value(
                state,
                entity_type="quotation",
                entity_id=entity_id,
                field_name=field_name,
                value=quotation[field_name],
                document=document,
                page=page_number,
                evidence_id=evidence_id,
                quote=match.group(0).strip() if match else None,
            )

    line_matches = list(re.finditer(r"(?im)^\s*Line\s+(\d+)\s*[:\-]?\s*(.*)$", text))
    for index, match in enumerate(line_matches, start=1):
        raw = match.group(2)
        line_id = _quote_line_id("", index)
        product = ""
        product_match = re.search(r"(?i)\bproduct:?\s+([A-Za-z0-9._-]+)", raw)
        if product_match:
            product = _clean_code(product_match.group(1))
        quantity_match = re.search(r"(?i)\bquantity\s*[:=]?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", raw)
        unit_match = re.search(r"(?i)\bunit\s*[:=]?\s*([A-Za-z%]+)", raw)
        price_match = re.search(
            r"(?i)\bunit price\s*[:=]?\s*(?:USD\s*|\$)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", raw
        )
        price_text = _clean(price_match.group(1)) if price_match else ""
        price_pending = any(
            token in raw.casefold() for token in ("pending", "tbd", "not quoted", "n/a")
        )
        description = raw.split(",")[0].strip()
        if "quantity" in description.casefold():
            description = re.split(r"(?i)\bquantity\b", description)[0].strip(" ,;:-")
        if not description or description.casefold().startswith("product"):
            description = product or line_id
        unit_price = _parse_decimal(price_text)
        quantity = _parse_decimal(quantity_match.group(1)) if quantity_match else None
        unit = _normalize_unit(unit_match.group(1)) if unit_match else ""
        quotation["lines"].append(
            {
                "line_id": line_id,
                "description": description,
                "product_code": product,
                "quantity": quantity,
                "unit": unit,
                "unit_price": unit_price,
                "included": True,
                "notes": [],
            }
        )
        if quantity is None:
            state.issue(
                "missing_quantity",
                f"Quotation {entity_id} line {line_id} has no readable quantity.",
                document_id=document.document_id,
                subject_id=f"{entity_id}:{line_id}",
                field_name="quantity",
                missing=[f"quantity for {entity_id}/{line_id}"],
                evidence_ids=[evidence_id],
            )
        if not unit:
            state.issue(
                "missing_field",
                f"Quotation {entity_id} line {line_id} has no unit of measure.",
                document_id=document.document_id,
                subject_id=f"{entity_id}:{line_id}",
                field_name="unit",
                missing=[f"unit for {entity_id}/{line_id}"],
                evidence_ids=[evidence_id],
            )
        if price_pending or not price_text:
            state.issue(
                "missing_price",
                f"Quotation {entity_id} line {line_id} has no unit price; none was invented.",
                document_id=document.document_id,
                subject_id=f"{entity_id}:{line_id}",
                field_name="unit_price",
                missing=[f"unit price for {entity_id}/{line_id}"],
                evidence_ids=[evidence_id],
            )
        _record_value(
            state,
            entity_type="quotation_line",
            entity_id=f"{entity_id}:{line_id}",
            field_name="line",
            value=match.group(0).strip(),
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            quote=match.group(0).strip(),
        )

    for exclusion_match in re.finditer(r"(?i)([^;\n]+?\bexcluded\b[^;\n]*)", text):
        phrase = exclusion_match.group(1).strip(" ,;:-")
        if "freight" in phrase.casefold():
            continue
        exclusion_id = f"EX-{_slug(phrase)[:32]}"
        cost_match = re.search(
            r"(?i)(?:estimated cost|cost)\s*(?:of|:)?\s*(?:USD\s*)?\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)",
            phrase,
        )
        description = re.sub(
            r"(?i),?\s*(?:estimated cost|cost)\s*(?:of|:)?\s*(?:USD\s*)?\$?\s*[0-9][0-9,]*(?:\.[0-9]+)?",
            "",
            phrase,
        ).strip(" ,;:-")
        quotation["exclusions"].append(
            {
                "exclusion_id": exclusion_id,
                "description": description or phrase,
                "category": "general",
                "estimated_cost": _parse_decimal(cost_match.group(1)) if cost_match else None,
                "quotation_id": entity_id,
            }
        )
        if cost_match is None:
            state.issue(
                "missing_price",
                f"Exclusion {exclusion_id} has no estimated cost; it is not added to the "
                "landed total.",
                document_id=document.document_id,
                subject_id=entity_id,
                field_name="estimated_cost",
                missing=[f"cost for exclusion {exclusion_id}"],
                evidence_ids=[evidence_id],
            )
    return True


def _rfq_from_text(state: _State, document: ProcurementDocument) -> bool:
    text = _page_text(document)
    rfq_id = _rfq_id_from_text(text)
    lines = list(
        re.finditer(
            r"(?im)^\s*Line\s+(\d+)\s*[:\-]?\s*(.+?)\bquantity\s*[:=]?\s*"
            r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*,?\s*unit\s*[:=]?\s*([A-Za-z%]+)"
            r"(?:\s*,?\s*product\s*[:=]?\s*([A-Za-z0-9._-]+))?",
            text,
        )
    )
    if not rfq_id and not lines:
        return False
    state.rfq = state.rfq or {
        "rfq_id": rfq_id or f"RFQ-{_slug(document.document_id)}",
        "project_name": _match_line(text, r"(?im)^\s*Project:\s*(.+)$") or document.title,
        "issued_date": _match_line(text, r"(?im)^\s*Issued date:\s*(.+)$"),
        "required_on_site_date": _match_line(text, r"(?im)^\s*Required on site date:\s*(.+)$"),
        "currency": _match_line(text, r"(?im)^\s*Currency:\s*([A-Z]{3})"),
        "lines": [],
        "notes": [],
    }
    page_number = document.pages[0].page_number if document.pages else 1
    for match in lines:
        line_id = f"L{match.group(1)}"
        quantity = _parse_decimal(match.group(3))
        if quantity is None:
            continue
        state.rfq["lines"].append(
            {
                "line_id": line_id,
                "description": match.group(2).strip(" ,;:-") or line_id,
                "quantity": quantity,
                "unit": _normalize_unit(match.group(4)),
                "product_code": _clean_code(match.group(5)) or None,
                "required_specs": [],
            }
        )
        _record_value(
            state,
            entity_type="rfq_line",
            entity_id=line_id,
            field_name="line",
            value=match.group(0).strip(),
            document=document,
            page=page_number,
            evidence_id=page_evidence_id(document.document_id, page_number),
            quote=match.group(0).strip(),
        )
    return True


def _requirements_from_text(state: _State, document: ProcurementDocument) -> bool:
    text = _page_text(document)
    matches = list(re.finditer(r"(?im)^\s*([A-Z]{2,}[A-Z0-9._-]*-\d+)\s*:\s*(.+)$", text))
    if not matches:
        return False
    page_number = document.pages[0].page_number if document.pages else 1
    for match in matches:
        requirement_id = match.group(1)
        rest = match.group(2).strip()
        expected_value = ""
        statement = rest
        expected_match = re.split(r"(?i)\s+Expected value:\s*", rest, maxsplit=1)
        if len(expected_match) == 2:
            statement, expected_value = expected_match[0].strip(), expected_match[1].strip()
        mandatory = True
        if re.search(r"(?i)\bnon[- ]mandatory\b|\boptional\b", rest):
            mandatory = False
        statement = re.sub(
            r"(?i)\s+(?:mandatory|non[- ]mandatory|optional)\.?\s*$", "", statement
        ).strip(" .")
        expected_value = re.sub(
            r"(?i)\s+(?:mandatory|non[- ]mandatory|optional)\.?\s*$", "", expected_value
        ).strip(" .")
        value, unit = _split_expected(expected_value)
        state.requirements[requirement_id] = {
            "requirement_id": requirement_id,
            "category": _infer_category(statement),
            "statement": statement or rest,
            "mandatory": mandatory,
            "expected_value": value or None,
            "unit": unit or None,
            "tolerance": _tolerance(statement),
            "standard_reference": value if _infer_category(statement) == "standard" else None,
        }
        _record_value(
            state,
            entity_type="requirement",
            entity_id=requirement_id,
            field_name="statement",
            value=match.group(0).strip(),
            document=document,
            page=page_number,
            evidence_id=page_evidence_id(document.document_id, page_number),
            quote=match.group(0).strip(),
        )
    return True


def _submittal_from_text(state: _State, document: ProcurementDocument) -> bool:
    """Extract a supplier submittal from plain text with requirement responses."""
    text = _page_text(document)
    matches = list(re.finditer(r"(?im)^\s*([A-Z]{2,}[A-Z0-9._-]*-\d+)\s*:\s*(.+)$", text))
    if not matches:
        return False
    supplier_id = _match_line(text, r"(?im)^\s*Supplier ID\s*:\s*(\S+)")
    supplier_name = _match_line(text, r"(?im)^\s*Supplier(?: name)?\s*:\s*(.+)$")
    if not supplier_id and not supplier_name:
        return False
    submittal_id = _match_line(text, r"(?im)^\s*Submittal(?: ID)?\s*:\s*(\S+)")
    submittal_id = submittal_id or f"SUB-{_slug(supplier_id or supplier_name)}"
    page_number = document.pages[0].page_number if document.pages else 1
    evidence_id = page_evidence_id(document.document_id, page_number)
    if submittal_id in state.submittals:
        state.issue(
            "contradictory_documents",
            f"Submittal {submittal_id} occurs in multiple documents.",
            subject_id=supplier_id or supplier_name,
            document_id=document.document_id,
            field_name="submittal_id",
            missing=[f"controlling version of {submittal_id}"],
            evidence_ids=[evidence_id],
        )
        return True
    submittal = {
        "submittal_id": submittal_id,
        "supplier_id": supplier_id or supplier_name,
        "quotation_id": _match_line(text, r"(?im)^\s*Quotation(?: ID)?\s*:\s*(\S+)"),
        "submitted_date": _match_line(text, r"(?im)^\s*Submitted date\s*:\s*(.+)$"),
        "items": [],
    }
    state.submittals[submittal_id] = submittal
    for match in matches:
        requirement_id = match.group(1)
        rest = match.group(2).strip()
        offered = _match_line(
            rest,
            r"(?i)Offered value\s*:\s*(.+?)(?:\s*[.;]\s*(?:Product|Manufacturer|Documentation)|\s*$)",
        )
        if not offered:
            continue
        value, unit = _split_expected(offered)
        item = {
            "requirement_id": requirement_id,
            "offered_value": value or offered,
            "unit": unit or None,
            "product_code": _match_line(rest, r"(?i)Product(?: code)?\s*:\s*([A-Za-z0-9._-]+)")
            or None,
            "manufacturer": _match_line(rest, r"(?i)Manufacturer\s*:\s*([^.;]+)") or None,
            "documentation_attached": bool(
                re.search(r"(?i)Documentation attached\s*:\s*(?:yes|true|y|1)\b", rest)
            ),
            "notes": [],
        }
        submittal["items"].append(item)
        _record_value(
            state,
            entity_type="submittal_item",
            entity_id=f"{submittal_id}:{requirement_id}",
            field_name="offered_value",
            value=match.group(0).strip(),
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            quote=match.group(0).strip(),
        )
    return bool(submittal["items"])


def _schedule_from_text(state: _State, document: ProcurementDocument) -> bool:
    text = _page_text(document)
    task_matches = list(re.finditer(r"(?im)^\s*Task\s+([A-Za-z0-9._-]+)\s*:\s*(.+)$", text))
    dependency_matches = list(
        re.finditer(
            r"(?im)^\s*Dependency\s+([A-Za-z0-9._-]+)\s*:\s*"
            r"([A-Za-z0-9._-]+)\s*(?:->|to)\s*([A-Za-z0-9._-]+)"
            r"(?:\s+lag\s*[:=]?\s*([0-9]+))?",
            text,
        )
    )
    if not task_matches and not dependency_matches:
        return False
    page_number = document.pages[0].page_number if document.pages else 1
    evidence_id = page_evidence_id(document.document_id, page_number)
    for match in task_matches:
        task_id = match.group(1)
        rest = match.group(2)
        state.schedule_tasks[task_id] = {
            "task_id": task_id,
            "name": rest.split(";")[0].strip() or task_id,
            "required_on_site_date": _match_line(
                rest, r"(?i)required_on_site_date\s*[:=]\s*([0-9-]+)"
            ),
            "duration_days": _parse_int(_match_line(rest, r"(?i)duration_days\s*[:=]\s*([0-9]+)"))
            or 0,
            "requires_equipment": bool(
                re.search(r"(?i)requires_equipment\s*[:=]\s*(true|yes|1)", rest)
            ),
            "milestone": bool(re.search(r"(?i)milestone\s*[:=]\s*(true|yes|1)", rest)),
        }
        _record_value(
            state,
            entity_type="schedule_task",
            entity_id=task_id,
            field_name="task",
            value=match.group(0).strip(),
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            quote=match.group(0).strip(),
        )
    for match in dependency_matches:
        dependency_id = match.group(1)
        state.schedule_dependencies.append(
            {
                "dependency_id": dependency_id,
                "predecessor_id": match.group(2),
                "successor_id": match.group(3),
                "lag_days": _parse_int(match.group(4)) or 0,
            }
        )
        _record_value(
            state,
            entity_type="schedule_dependency",
            entity_id=dependency_id,
            field_name="dependency",
            value=match.group(0).strip(),
            document=document,
            page=page_number,
            evidence_id=evidence_id,
            quote=match.group(0).strip(),
        )
    state.schedule_id = state.schedule_id or f"SCH-{_slug(document.document_id)}"
    return True


# ---------------------------------------------------------------------------
# Model-assisted extraction (optional, validated)
# ---------------------------------------------------------------------------


def _validate_model_field(
    state: _State,
    document: ProcurementDocument,
    field_value: ModelFieldValue | None,
    fact_type: FactType,
    label: str,
    *,
    document_id: str,
) -> str | None:
    if field_value is None:
        return None
    page_text = {page.page_number: page.text for page in document.pages}.get(field_value.page)
    if page_text is None:
        state.issue(
            "invalid_evidence",
            f"Model field {label!r} references page {field_value.page}, which does not exist.",
            document_id=document_id,
            field_name=label,
            blocking=False,
            evidence_ids=[],
        )
        return None
    if (
        re.sub(r"\s+", " ", field_value.quote).strip().casefold()
        not in re.sub(r"\s+", " ", page_text).strip().casefold()
    ):
        state.issue(
            "invalid_evidence",
            f"Model field {label!r} quote cannot be matched on page {field_value.page}.",
            document_id=document_id,
            field_name=label,
            blocking=False,
            evidence_ids=[],
        )
        return None
    source_quote = field_value.quote
    if label.endswith(".unit_price"):
        price_source = re.search(
            r"(?i)(?:unit price|price per [a-z]+|priced at)\s*[:=]?\s*"
            r"(?:[A-Z]{3}\s*|[$??]\s*)?([0-9][0-9,]*(?:\.[0-9]+)?)",
            source_quote,
        )
        source_quote = price_source.group(1) if price_source else ""
    if not value_supported_by_text(fact_type, field_value.value, field_value.value, source_quote):
        state.issue(
            "invalid_evidence",
            f"Model field {label!r} value is not supported by its cited quote.",
            document_id=document_id,
            field_name=label,
            blocking=False,
            evidence_ids=[],
        )
        return None
    if label.startswith("line["):
        index, field_name = label.removeprefix("line[").split("].")
        entity_type, entity_id = "quotation_line", f"{document.document_id}:L{index}"
    else:
        entity_type, entity_id, field_name = "quotation", document.document_id, label
    state.proof(
        entity_type=entity_type,
        entity_id=entity_id,
        field_name=field_name,
        value=field_value.value,
        document=document,
        page=field_value.page,
        evidence_id=page_evidence_id(document.document_id, field_value.page),
        quote=field_value.quote,
    )
    return field_value.value.strip()


def _model_quotation(
    state: _State,
    document: ProcurementDocument,
    extractor: StructuredExtractor,
) -> bool:
    prompt_parts = [f"Document: {document.title} ({document.document_id})"]
    for page in document.pages:
        prompt_parts.append(f"\n--- PAGE {page.page_number} ---\n{page.text}")
    try:
        state.model_attempted = True
        state.model_calls += 1
        result = extractor.extract(
            prompt="\n".join(prompt_parts),
            schema=ModelQuotationPayload,
            system_instruction=_QUOTATION_SYSTEM,
            prompt_version=PROMPT_VERSION,
        )
        payload = ModelQuotationPayload.model_validate(result.payload)
        state.model_records.append(result)
    except (ValidationError, ValueError, TypeError, ModelOutputInvalidError) as exc:
        state.model_failed = True
        state.model_notes.append(f"model output rejected: {type(exc).__name__}")
        return False
    except ModelNotConfiguredError as exc:
        state.model_failed = True
        state.model_notes.append(exc.message)
        return False
    except ModelRequestError as exc:
        state.model_failed = True
        state.model_notes.append(exc.message)
        return False

    quotation = payload.quotation
    if quotation is None:
        state.model_notes.append("model returned no quotation")
        return False
    supplier_name = _validate_model_field(
        state,
        document,
        quotation.supplier_name,
        FactType.SUPPLIER,
        "supplier_name",
        document_id=document.document_id,
    )
    quotation_id = _validate_model_field(
        state,
        document,
        quotation.quotation_id,
        FactType.OTHER,
        "quotation_id",
        document_id=document.document_id,
    )
    if not supplier_name or not quotation_id:
        state.model_failed = True
        return False
    supplier_id = _validate_model_field(
        state,
        document,
        quotation.supplier_id,
        FactType.OTHER,
        "supplier_id",
        document_id=document.document_id,
    )
    currency = _validate_model_field(
        state,
        document,
        quotation.currency,
        FactType.OTHER,
        "currency",
        document_id=document.document_id,
    )
    issued_date = _validate_model_field(
        state,
        document,
        quotation.issued_date,
        FactType.DATE,
        "issued_date",
        document_id=document.document_id,
    )
    delivery_weeks = _validate_model_field(
        state,
        document,
        quotation.delivery_weeks,
        FactType.OTHER,
        "delivery_weeks",
        document_id=document.document_id,
    )
    lines: list[dict[str, Any]] = []
    for index, line in enumerate(quotation.lines, start=1):
        description = _validate_model_field(
            state,
            document,
            line.description,
            FactType.OTHER,
            f"line[{index}].description",
            document_id=document.document_id,
        )
        product = _validate_model_field(
            state,
            document,
            line.product_code,
            FactType.PRODUCT,
            f"line[{index}].product_code",
            document_id=document.document_id,
        )
        quantity = _validate_model_field(
            state,
            document,
            line.quantity,
            FactType.QUANTITY,
            f"line[{index}].quantity",
            document_id=document.document_id,
        )
        unit = _validate_model_field(
            state,
            document,
            line.unit,
            FactType.UNIT,
            f"line[{index}].unit",
            document_id=document.document_id,
        )
        price = _validate_model_field(
            state,
            document,
            line.unit_price,
            FactType.PRICE,
            f"line[{index}].unit_price",
            document_id=document.document_id,
        )
        if not description or quantity is None or not unit:
            continue
        parsed_quantity = _parse_decimal(quantity)
        if parsed_quantity is None:
            continue
        lines.append(
            {
                "line_id": _quote_line_id("", index),
                "description": description,
                "product_code": _clean_code(product),
                "quantity": parsed_quantity,
                "unit": _normalize_unit(unit),
                "unit_price": _parse_decimal(price),
                "included": True,
                "notes": [],
            }
        )
    if not lines:
        state.model_failed = True
        return False
    key = quotation_id
    if key in state.quotations and state.quotations[key]["document_id"] != document.document_id:
        state.issue(
            "contradictory_documents",
            f"Quotation {key} occurs in multiple documents. Confirm the controlling version.",
            document_id=document.document_id,
            subject_id=key,
            field_name="quotation_id",
            missing=[f"controlling version of {key}"],
            evidence_ids=[page_evidence_id(document.document_id, quotation.quotation_id.page)],
        )
        return False
    for index, proof in enumerate(state.provenance):
        if proof.entity_type == "quotation" and proof.entity_id == document.document_id:
            state.provenance[index] = proof.model_copy(update={"entity_id": key})
        elif proof.entity_type == "quotation_line" and proof.entity_id.startswith(
            f"{document.document_id}:"
        ):
            state.provenance[index] = proof.model_copy(
                update={"entity_id": f"{key}:{proof.entity_id.rsplit(':', 1)[1]}"}
            )
    existing = state.quotations.get(key, {})
    state.quotations[key] = {
        **existing,
        "quotation_id": quotation_id,
        "supplier_id": supplier_id or existing.get("supplier_id", ""),
        "supplier_name": existing.get("supplier_name") or supplier_name or "",
        "currency": existing.get("currency") or currency or "",
        "issued_date": existing.get("issued_date") or issued_date or "",
        "valid_until": existing.get("valid_until", ""),
        "delivery_weeks": existing.get("delivery_weeks") or delivery_weeks or "",
        "tax_rate": existing.get("tax_rate", ""),
        "tax_included": existing.get("tax_included", ""),
        "freight_cost": existing.get("freight_cost", ""),
        "freight_included": existing.get("freight_included", ""),
        "lines": lines,
        "exclusions": existing.get("exclusions", []),
        "document_id": document.document_id,
    }
    page_number = quotation.supplier_name.page
    state.proof(
        entity_type="quotation",
        entity_id=key,
        field_name="supplier_name",
        value=supplier_name,
        document=document,
        page=page_number,
        evidence_id=page_evidence_id(document.document_id, page_number),
        quote=quotation.supplier_name.quote,
    )
    state.model_succeeded = True
    return True


# ---------------------------------------------------------------------------
# Reconciliation and pack construction
# ---------------------------------------------------------------------------


def _reconcile_and_build(
    state: _State,
    documents: list[ProcurementDocument],
    *,
    pack_id: str,
    title: str | None,
) -> tuple[ProcurementPack, list[ExtractionIssue], dict[str, Any]]:
    # Supplier identity normalization: casefolded name -> explicit supplier ID.
    supplier_by_name: dict[str, str] = {}
    supplier_names: dict[str, set[str]] = {}
    for quotation in state.quotations.values():
        name = _clean(quotation.get("supplier_name"))
        explicit_id = _clean(quotation.get("supplier_id"))
        if not name and not explicit_id:
            continue
        key = _normalize_name(name or explicit_id)
        if explicit_id:
            supplier_by_name[key] = explicit_id
        supplier_names.setdefault(key, set()).add(name or explicit_id)
        if not explicit_id and key in supplier_by_name:
            quotation["supplier_id"] = supplier_by_name[key]
    for key, names in supplier_names.items():
        if len(names) > 1:
            state.issue(
                "contradictory_documents",
                f"Supplier identity {key!r} appears with different names: {sorted(names)}.",
                severity=Severity.HIGH,
                blocking=True,
                subject_id=supplier_by_name.get(key, key),
                field_name="supplier_name",
                missing=["a single consistent supplier name"],
            )
    for quotation in state.quotations.values():
        name = _clean(quotation.get("supplier_name"))
        explicit_id = _clean(quotation.get("supplier_id"))
        normalized = _normalize_name(name or explicit_id)
        if not explicit_id:
            quotation["supplier_id"] = supplier_by_name.get(normalized, name or normalized)
            state.derived_identifiers.append(
                f"supplier_id derived from supplied name: {quotation['supplier_id']}"
            )
        if not name:
            quotation["supplier_name"] = quotation["supplier_id"]
        if not _clean(quotation.get("quotation_id")):
            quotation["quotation_id"] = f"Q-{_slug(quotation['supplier_name'])}"
            state.derived_identifiers.append(
                f"quotation_id derived from supplier name: {quotation['quotation_id']}"
            )
            state.issue(
                "missing_field",
                "A quotation had no source identifier; an internal ID was derived from "
                "the supplied supplier name.",
                severity=Severity.MEDIUM,
                blocking=False,
                subject_id=quotation["quotation_id"],
                field_name="quotation_id",
                missing=["quotation identifier"],
            )

    rfq_lines = state.rfq.get("lines", []) if state.rfq else []
    product_to_line = {
        _clean(line.get("product_code")).casefold(): line["line_id"]
        for line in rfq_lines
        if _clean(line.get("product_code"))
    }
    description_to_line = {
        _normalize_name(line.get("description", "")): line["line_id"]
        for line in rfq_lines
        if _normalize_name(line.get("description", ""))
    }
    rfq_line_by_id = {line["line_id"]: line for line in rfq_lines}

    for quotation in state.quotations.values():
        quotation_id = quotation["quotation_id"]
        if not quotation.get("currency"):
            rfq_currency = (state.rfq or {}).get("currency", "")
            quotation["currency"] = rfq_currency or "USD"
            state.issue(
                "missing_field",
                f"Quotation {quotation_id} does not state a currency; bid comparison is "
                "unsafe until it is confirmed.",
                document_id=quotation.get("document_id"),
                subject_id=quotation_id,
                field_name="currency",
                missing=[f"currency for {quotation_id}"],
            )
        used_line_ids: set[str] = set()
        for index, line in enumerate(quotation["lines"], start=1):
            product = _clean(line.get("product_code")).casefold()
            description = _normalize_name(line.get("description", ""))
            supplied_line_id = _clean(line.get("line_id"))
            reconciled_id = product_to_line.get(product) or description_to_line.get(description)
            if reconciled_id is None:
                if supplied_line_id in rfq_line_by_id:
                    reconciled_id = supplied_line_id
                elif rfq_lines and index <= len(rfq_lines):
                    reconciled_id = rfq_lines[index - 1]["line_id"]
                    state.issue(
                        "contradictory_terms",
                        f"Quotation {quotation_id} line {supplied_line_id} has no exact RFQ match.",
                        document_id=quotation.get("document_id"),
                        subject_id=f"{quotation_id}:{reconciled_id}",
                        field_name="line_id",
                        missing=["confirmed RFQ line mapping"],
                    )
                else:
                    reconciled_id = supplied_line_id or f"L{index}"
            if reconciled_id in used_line_ids:
                reconciled_id = f"{reconciled_id}-{index}"
            used_line_ids.add(reconciled_id)
            line["line_id"] = reconciled_id
            if reconciled_id != supplied_line_id:
                for proof_index, proof in enumerate(state.provenance):
                    if (
                        proof.entity_type == "quotation_line"
                        and proof.entity_id == f"{quotation_id}:{supplied_line_id}"
                    ):
                        state.provenance[proof_index] = proof.model_copy(
                            update={"entity_id": f"{quotation_id}:{reconciled_id}"}
                        )
            rfq_line = rfq_line_by_id.get(reconciled_id)
            if rfq_line is not None:
                requested_product = _clean(rfq_line.get("product_code"))
                quoted_product = _clean(line.get("product_code"))
                if (
                    requested_product
                    and quoted_product
                    and requested_product.casefold() != quoted_product.casefold()
                ):
                    state.issue(
                        "contradictory_terms",
                        f"Quotation {quotation_id} line {reconciled_id} quotes product "
                        f"{quoted_product!r}, but the RFQ requests {requested_product!r}. "
                        "Product equivalence is not assumed.",
                        document_id=quotation.get("document_id"),
                        subject_id=f"{quotation_id}:{reconciled_id}",
                        field_name="product_code",
                        missing=["matching or equivalent product evidence"],
                    )
                rfq_unit = _normalize_unit(rfq_line.get("unit", ""))
                quote_unit = _normalize_unit(line.get("unit", ""))
                if rfq_unit and quote_unit and rfq_unit != quote_unit:
                    state.issue(
                        "incompatible_units",
                        f"Quotation {quotation_id} line {reconciled_id} uses {quote_unit!r}, "
                        f"but the RFQ line uses {rfq_unit!r}.",
                        document_id=quotation.get("document_id"),
                        subject_id=f"{quotation_id}:{reconciled_id}",
                        field_name="unit",
                        missing=["compatible normalized unit"],
                    )
                else:
                    line["unit"] = rfq_unit or quote_unit
                if (
                    line.get("quantity") is not None
                    and rfq_line.get("quantity") is not None
                    and line["quantity"] != rfq_line["quantity"]
                ):
                    state.issue(
                        "contradictory_terms",
                        f"Quotation {quotation_id} line {reconciled_id} quotes quantity "
                        f"{line['quantity']}, but the RFQ requests {rfq_line['quantity']}.",
                        document_id=quotation.get("document_id"),
                        subject_id=f"{quotation_id}:{reconciled_id}",
                        field_name="quantity",
                        missing=["matching quoted quantity"],
                    )
        if rfq_lines:
            missing_lines = [
                line["line_id"] for line in rfq_lines if line["line_id"] not in used_line_ids
            ]
            if missing_lines:
                state.issue(
                    "contradictory_terms",
                    f"Quotation {quotation_id} does not price RFQ line(s): "
                    f"{', '.join(missing_lines)}.",
                    document_id=quotation.get("document_id"),
                    subject_id=quotation_id,
                    field_name="line_items",
                    missing=[f"priced lines {', '.join(missing_lines)}"],
                )

    # Map submittal supplier names/IDs to the normalized supplier IDs.
    supplier_lookup: dict[str, str] = {}
    for quotation in state.quotations.values():
        supplier_lookup[_normalize_name(quotation["supplier_id"])] = quotation["supplier_id"]
        supplier_lookup[_normalize_name(quotation["supplier_name"])] = quotation["supplier_id"]
    for submittal in state.submittals.values():
        raw_supplier = _clean(submittal.get("supplier_id"))
        normalized = supplier_lookup.get(_normalize_name(raw_supplier), raw_supplier)
        submittal["supplier_id"] = normalized
        candidates = [
            quotation["quotation_id"]
            for quotation in state.quotations.values()
            if quotation["supplier_id"] == normalized
        ]
        if submittal.get("quotation_id"):
            if submittal["quotation_id"] not in candidates:
                state.issue(
                    "contradictory_documents",
                    f"Submittal {submittal['submittal_id']} does not reference a quotation "
                    f"belonging to supplier {normalized}.",
                    subject_id=normalized,
                    field_name="quotation_id",
                    missing=["confirmed supplier and quotation association"],
                )
        else:
            if len(candidates) == 1:
                submittal["quotation_id"] = candidates[0]
            else:
                state.issue(
                    "missing_field",
                    f"Submittal {submittal['submittal_id']} has no matching quotation.",
                    subject_id=submittal["submittal_id"],
                    field_name="quotation_id",
                    missing=[f"quotation for {submittal['submittal_id']}"],
                )

    if not state.quotations:
        state.issue(
            "insufficient_evidence",
            "No supplier quotation could be extracted from the supplied documents.",
            severity=Severity.CRITICAL,
            blocking=True,
            field_name="quotations",
            missing=["at least one supplier quotation with line prices"],
        )
    if state.rfq is None or not state.rfq.get("lines"):
        state.issue(
            "missing_document",
            "No RFQ with requested line items could be extracted; bid leveling cannot "
            "reconcile quoted lines.",
            severity=Severity.CRITICAL,
            blocking=True,
            field_name="rfq",
            missing=["RFQ line items"],
        )
    if not state.requirements:
        state.issue(
            "missing_requirement",
            "No technical requirements could be extracted; compliance cannot be assessed.",
            severity=Severity.CRITICAL,
            blocking=True,
            field_name="technical_requirements",
            missing=["technical requirements"],
        )
    if not state.submittals:
        state.issue(
            "missing_submittal",
            "No supplier submittals could be extracted; compliance cannot be verified.",
            severity=Severity.CRITICAL,
            blocking=True,
            field_name="submittals",
            missing=["supplier submittals"],
        )
    if not state.schedule_tasks:
        state.issue(
            "missing_date",
            "No project schedule tasks could be extracted; delivery dates cannot be validated.",
            severity=Severity.CRITICAL,
            blocking=True,
            field_name="schedule",
            missing=["project schedule and required on-site date"],
        )

    rfq: RFQDocument | None = None
    if state.rfq is not None:
        try:
            issued = _parse_date(state.rfq.get("issued_date"))
            required = _parse_date(state.rfq.get("required_on_site_date"))
            if issued is None or required is None:
                state.issue(
                    "missing_date",
                    "The RFQ does not state a readable issue and required on-site date.",
                    severity=Severity.CRITICAL,
                    blocking=True,
                    field_name="rfq_dates",
                    missing=["RFQ issue date and required on-site date"],
                )
            rfq_currency = state.rfq.get("currency")
            if not rfq_currency:
                state.issue(
                    "missing_field",
                    "The RFQ does not state the evaluation currency.",
                    severity=Severity.CRITICAL,
                    field_name="currency",
                    missing=["RFQ evaluation currency"],
                )
            if issued is not None and required is not None and rfq_currency:
                rfq = RFQDocument(
                    rfq_id=state.rfq["rfq_id"],
                    project_name=state.rfq.get("project_name") or "Supplied procurement pack",
                    issued_date=issued,
                    required_on_site_date=required,
                    currency=rfq_currency,
                    line_items=[
                        RFQLineItem(
                            line_id=line["line_id"],
                            description=line["description"],
                            quantity=line["quantity"],
                            unit=line["unit"],
                            product_code=line.get("product_code"),
                            required_specs=line.get("required_specs", []),
                        )
                        for line in state.rfq["lines"]
                    ],
                    notes=state.rfq.get("notes", []),
                )
        except ValidationError as exc:
            state.issue(
                "invalid_evidence",
                "The extracted RFQ failed schema validation.",
                severity=Severity.CRITICAL,
                blocking=True,
                field_name="rfq",
                missing=[
                    ".".join(map(str, exc.errors(include_url=False)[0]["loc"]))
                    or "valid RFQ fields"
                ],
            )

    quotations: list[SupplierQuotation] = []
    for quotation in state.quotations.values():
        try:
            issued = _parse_date(quotation.get("issued_date"))
            valid_until = _parse_date(quotation.get("valid_until"))
            delivery = _parse_int(quotation.get("delivery_weeks"))
            tax_rate = _parse_rate(quotation.get("tax_rate"))
            tax_included = _parse_bool(quotation.get("tax_included"), default=False)
            freight_cost = _parse_decimal(quotation.get("freight_cost"))
            freight_included = _parse_bool(quotation.get("freight_included"), default=False)
            exclusions = [
                ScopeExclusion(
                    exclusion_id=exclusion["exclusion_id"],
                    description=exclusion["description"],
                    category=exclusion.get("category", "general"),
                    estimated_cost=exclusion.get("estimated_cost"),
                )
                for exclusion in quotation.get("exclusions", [])
                if _clean(exclusion.get("description"))
            ]
            lines = [
                QuoteLineItem(
                    line_id=line["line_id"],
                    description=line.get("description") or line["line_id"],
                    product_code=line.get("product_code") or None,
                    quantity=line["quantity"],
                    unit=line.get("unit") or "ea",
                    unit_price=line.get("unit_price"),
                    included=bool(line.get("included", True)),
                    notes=line.get("notes", []),
                )
                for line in quotation["lines"]
                if line.get("quantity") is not None and _clean(line.get("unit"))
            ]
            if not lines:
                state.issue(
                    "insufficient_evidence",
                    f"Quotation {quotation['quotation_id']} has no complete line items.",
                    severity=Severity.CRITICAL,
                    blocking=True,
                    subject_id=quotation["quotation_id"],
                    field_name="line_items",
                    missing=["complete quotation line items"],
                )
                continue
            quotations.append(
                SupplierQuotation(
                    quotation_id=quotation["quotation_id"],
                    supplier_id=quotation["supplier_id"],
                    supplier_name=quotation["supplier_name"],
                    currency=quotation.get("currency") or "USD",
                    issued_date=issued,
                    valid_until=valid_until,
                    line_items=lines,
                    exclusions=exclusions,
                    freight_cost=freight_cost,
                    freight_included=freight_included,
                    tax_rate=tax_rate,
                    tax_included=tax_included,
                    delivery_weeks=delivery,
                    notes=quotation.get("notes", []),
                    synthetic=(
                        bool(documents) and all(document.synthetic for document in documents)
                    ),
                )
            )
        except (ValidationError, KeyError) as exc:
            state.issue(
                "invalid_evidence",
                f"Quotation {quotation.get('quotation_id', 'unknown')} failed schema validation.",
                severity=Severity.CRITICAL,
                blocking=True,
                subject_id=quotation.get("quotation_id"),
                field_name="quotation",
                missing=[str(exc)],
            )

    requirements = [
        TechnicalRequirement(**requirement) for requirement in state.requirements.values()
    ]
    submittals = [
        SupplierSubmittal(
            submittal_id=submittal["submittal_id"],
            supplier_id=submittal["supplier_id"],
            quotation_id=submittal.get("quotation_id") or "",
            submitted_date=_parse_date(submittal.get("submitted_date")),
            items=[SubmittalItem(**item) for item in submittal["items"]],
            synthetic=(bool(documents) and all(document.synthetic for document in documents)),
        )
        for submittal in state.submittals.values()
        if submittal.get("quotation_id")
    ]
    schedule = None
    if state.schedule_tasks:
        schedule = SchedulePlan(
            schedule_id=state.schedule_id or "SCH-SUPPLIED",
            project_start=state.project_start,
            project_finish_target=state.project_finish_target,
            tasks=[
                ScheduleTask(
                    task_id=task["task_id"],
                    name=task["name"],
                    required_on_site_date=_parse_date(task.get("required_on_site_date")),
                    duration_days=task.get("duration_days", 0),
                    requires_equipment=task.get("requires_equipment", False),
                    milestone=task.get("milestone", False),
                )
                for task in state.schedule_tasks.values()
            ],
            dependencies=[
                ScheduleDependency(**dependency) for dependency in state.schedule_dependencies
            ],
            synthetic=(bool(documents) and all(document.synthetic for document in documents)),
        )
    catalog = None
    if state.catalog_entries:
        catalog = ProductCatalog(
            catalog_id=state.catalog_id or "CAT-SUPPLIED",
            entries=[
                ProductCatalogEntry(
                    catalog_id=entry["catalog_id"],
                    product_id=entry["product_id"],
                    manufacturer=entry["manufacturer"],
                    category=entry["category"],
                    description=entry["description"],
                    attributes=entry["attributes"],
                    unit=entry["unit"],
                    reference_price=entry["reference_price"],
                    currency=entry["currency"],
                    synthetic=entry["synthetic"],
                )
                for entry in state.catalog_entries
            ],
            synthetic=(bool(documents) and all(document.synthetic for document in documents)),
        )

    pack_currency = (
        (rfq.currency if rfq is not None else "")
        or (Counter(q.currency for q in quotations).most_common(1)[0][0] if quotations else "")
        or "USD"
    )
    if rfq is not None and rfq.currency != pack_currency:
        pack_currency = rfq.currency

    issues = state.issues
    status = (
        "insufficient_evidence"
        if any(issue.blocking for issue in issues) or not quotations
        else "ok"
    )
    summary = {
        "document_count": len(documents),
        "document_ids": [document.document_id for document in documents],
        "quotation_count": len(quotations),
        "rfq_line_count": len(rfq.line_items) if rfq is not None else 0,
        "requirement_count": len(requirements),
        "submittal_count": len(submittals),
        "schedule_task_count": len(schedule.tasks) if schedule is not None else 0,
        "catalog_entry_count": len(catalog.entries) if catalog is not None else 0,
        "blocking_issue_count": sum(1 for issue in issues if issue.blocking),
        "issue_count": len(issues),
        "derived_identifiers": state.derived_identifiers,
        "model_attempted": state.model_attempted,
        "model_succeeded": state.model_succeeded,
        "model_failed": state.model_failed,
        "model_notes": state.model_notes,
        "status": status,
        "source_mode": "uploaded_documents",
    }
    pack_input = ProcurementPackInput(
        pack_id=pack_id,
        title=title or ((rfq.project_name if rfq else "") or "Supplied document pack"),
        description=(
            "Pack built from supplied procurement documents. Values are extracted only "
            "when supported by document/page/table/row evidence."
        ),
        synthetic=(bool(documents) and all(document.synthetic for document in documents)),
        currency=pack_currency,
        rfq=rfq,
        quotations=quotations,
        technical_requirements=requirements,
        submittals=submittals,
        schedule=schedule,
        excluded_scope=[
            ScopeExclusion(
                exclusion_id=exclusion["exclusion_id"],
                description=exclusion["description"],
                category=exclusion.get("category", "general"),
                estimated_cost=exclusion.get("estimated_cost"),
            )
            for exclusion in state.pack_exclusions
            if _clean(exclusion.get("description"))
        ],
        catalog=catalog,
        documents=documents,
        metadata={
            "source_mode": "uploaded_documents",
            "extraction_summary": summary,
            "extraction_issues": [issue.model_dump(mode="json") for issue in issues],
            "extraction_provenance": [
                record.model_dump(mode="json") for record in state.provenance
            ],
            "user_supplied": not (
                bool(documents) and all(document.synthetic for document in documents)
            ),
            "warning": (
                "USER-SUPPLIED DOCUMENTS: extracted values are evidence-linked decision "
                "support only. Missing or contradictory fields are escalated, not invented."
            ),
        },
    )
    pack = normalize_pack(pack_input)
    sources = {record.evidence_id: record for record in pack.evidence}
    linked = {}
    for proof in state.provenance:
        entity_id = proof.entity_id
        evidence_id = None
        if proof.entity_type == "quotation_line" and ":" in entity_id:
            evidence_id = quote_line_evidence_id(*entity_id.rsplit(":", 1))
        elif proof.entity_type == "quotation":
            if proof.field == "delivery_weeks":
                evidence_id = quote_delivery_evidence_id(entity_id)
            elif proof.field in {"tax_rate", "tax_included"}:
                evidence_id = quote_tax_evidence_id(entity_id)
            elif proof.field in {"freight_cost", "freight_included"}:
                evidence_id = quote_freight_evidence_id(entity_id)
        elif proof.entity_type == "requirement":
            evidence_id = requirement_evidence_id(entity_id)
        elif proof.entity_type == "submittal_item" and ":" in entity_id:
            evidence_id = submittal_item_evidence_id(*entity_id.rsplit(":", 1))
        elif proof.entity_type == "schedule_task":
            evidence_id = task_evidence_id(entity_id)
        elif proof.entity_type == "catalog_entry" and catalog is not None:
            evidence_id = catalog_evidence_id(catalog.catalog_id, entity_id)
        elif proof.entity_type == "exclusion" and ":" in entity_id:
            evidence_id = exclusion_evidence_id(*entity_id.rsplit(":", 1))
        source = sources.get(proof.evidence_id)
        if evidence_id in sources and source is not None:
            linked[evidence_id] = {
                "document_id": source.document_id,
                "page": source.page,
                "table_id": source.table_id,
                "row_id": source.row_id,
                "quote": (source.content if source.table_id else proof.quote or source.quote),
                "source_path": source.source_path,
                "synthetic": source.synthetic,
            }
    pack.evidence = [
        record.model_copy(update=linked[record.evidence_id])
        if record.evidence_id in linked
        else record
        for record in pack.evidence
    ]
    return pack, issues, summary


def extraction_issues(pack: ProcurementPack) -> list[ExtractionIssue]:
    """Read validated diagnostic records for document-derived packs."""
    raw_issues = pack.metadata.get("extraction_issues")
    if pack.metadata.get("source_mode") != "uploaded_documents" or not isinstance(raw_issues, list):
        return []
    issues = []
    for item in raw_issues:
        try:
            issues.append(ExtractionIssue.model_validate(item))
        except ValidationError:
            issues.append(
                ExtractionIssue(code="invalid_evidence", message="Invalid extraction diagnostic.")
            )
    return issues


def _try_model_assist(
    state: _State,
    documents: list[ProcurementDocument],
    *,
    use_model: bool,
    extractor: StructuredExtractor | None,
    settings: Settings,
) -> None:
    if not use_model:
        return
    resolved = extractor or GeminiStructuredExtractor(settings)
    for document in documents:
        document_type = _detect_document_type(document)
        if document_type != "supplier_quotation":
            continue
        has_lines = any(
            quotation.get("document_id") == document.document_id and quotation.get("lines")
            for quotation in state.quotations.values()
        )
        if has_lines:
            continue
        _model_quotation(state, document, resolved)


def build_pack_from_documents(
    documents: list[ProcurementDocument],
    *,
    pack_id: str | None = None,
    title: str | None = None,
    use_model: bool = False,
    extractor: StructuredExtractor | None = None,
    settings: Settings | None = None,
) -> PackBuildResult:
    """Extract, reconcile, and validate a procurement pack from documents.

    Args:
        documents: Ingested procurement documents with page/table provenance.
        pack_id: Optional stable pack ID. Defaults to an ID derived from the first
            document's identifier.
        title: Optional pack title. Defaults to the extracted RFQ project name.
        use_model: Request optional Gemini assistance for unstructured quotations.
        extractor: Injectable structured extractor for tests; defaults to Gemini.
        settings: Optional settings override.

    Returns:
        A validated pack plus explicit extraction issues and field provenance. The
        status is ``insufficient_evidence`` whenever a blocking issue exists.
    """
    timer = Stopwatch()
    state = _State()
    state.documents_seen = [document.document_id for document in documents]
    resolved_settings = settings or get_settings()
    try:
        for document in documents:
            document_type = _detect_document_type(document)
            handled_types: set[str] = set()
            for page in document.pages:
                for table in page.tables:
                    handled = False
                    if document_type == "supplier_quotation":
                        handled = _extract_quotation_table(state, document, page.page_number, table)
                        if handled:
                            handled_types.add("quotation")
                    elif document_type == "rfq":
                        handled = _extract_rfq_table(state, document, page.page_number, table)
                        if handled:
                            handled_types.add("rfq")
                    elif document_type == "technical_specification":
                        handled = _extract_requirement_table(
                            state, document, page.page_number, table
                        )
                        if handled:
                            handled_types.add("requirement")
                    elif document_type == "supplier_submittal":
                        handled = _extract_submittal_table(state, document, page.page_number, table)
                        if handled:
                            handled_types.add("submittal")
                    elif document_type in {"project_schedule", "schedule"}:
                        handled = _extract_schedule_table(state, document, page.page_number, table)
                        if handled:
                            handled_types.add("schedule")
                    elif document_type == "excluded_scope":
                        handled = _extract_exclusion_table(state, document, page.page_number, table)
                    elif document_type == "product_catalog":
                        handled = _extract_catalog_table(state, document, page.page_number, table)
                    if handled:
                        continue
                    # Type-agnostic fallbacks for tables with recognizable headers.
                    if _extract_quotation_table(state, document, page.page_number, table):
                        handled_types.add("quotation")
                        continue
                    if _extract_requirement_table(state, document, page.page_number, table):
                        handled_types.add("requirement")
                        continue
                    if _extract_submittal_table(state, document, page.page_number, table):
                        handled_types.add("submittal")
                        continue
                    if _extract_schedule_table(state, document, page.page_number, table):
                        handled_types.add("schedule")
                        continue
                    if _extract_exclusion_table(state, document, page.page_number, table):
                        continue
                    if _extract_catalog_table(state, document, page.page_number, table):
                        continue
                    if _extract_rfq_table(state, document, page.page_number, table):
                        handled_types.add("rfq")
                        continue

            # Text fallbacks run only when no table already supplied that entity type
            # from this document, preventing duplicate RFQ lines or quotation lines.
            if document_type == "supplier_quotation":
                if "quotation" not in handled_types:
                    _quotation_from_text(state, document)
            elif document_type == "rfq":
                if "rfq" not in handled_types:
                    _rfq_from_text(state, document)
            elif document_type == "technical_specification":
                if "requirement" not in handled_types:
                    _requirements_from_text(state, document)
            elif document_type == "supplier_submittal":
                if "submittal" not in handled_types:
                    _submittal_from_text(state, document)
            elif document_type in {"project_schedule", "schedule"}:
                if "schedule" not in handled_types:
                    _schedule_from_text(state, document)
            else:
                # Unstructured documents: try every conservative text pattern.
                _quotation_from_text(state, document)
                _rfq_from_text(state, document)
                _requirements_from_text(state, document)
                _schedule_from_text(state, document)

        _try_model_assist(
            state,
            documents,
            use_model=use_model,
            extractor=extractor,
            settings=resolved_settings,
        )
        resolved_pack_id = pack_id or (
            f"pack-{_slug(documents[0].document_id)}" if documents else "pack-documents"
        )
        pack, issues, summary = _reconcile_and_build(
            state, documents, pack_id=resolved_pack_id, title=title
        )
        if state.model_attempted:
            usage = {
                name: sum(getattr(record, name) for record in state.model_records)
                if len(state.model_records) == state.model_calls
                and all(getattr(record, name) is not None for record in state.model_records)
                else None
                for name in ("input_tokens", "output_tokens")
            }
            telemetry = model_telemetry(
                model=state.model_records[0].model
                if state.model_records
                else resolved_settings.gemini_model,
                prompt_version=PROMPT_VERSION,
                latency_ms=timer.elapsed_ms(),
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"],
                input_cost_per_million_usd=resolved_settings.gemini_input_cost_per_million_usd,
                output_cost_per_million_usd=resolved_settings.gemini_output_cost_per_million_usd,
                model_calls=state.model_calls,
                model_succeeded=state.model_succeeded,
                model_failed=state.model_failed,
                validation_outcome=ValidationOutcome.FAILED
                if state.model_failed
                else ValidationOutcome.PASSED,
            )
            pack.extraction_telemetry = telemetry
        return PackBuildResult(
            status="ok" if summary["status"] == "ok" else "insufficient_evidence",
            pack=pack,
            issues=issues,
            provenance=state.provenance,
            summary=summary,
        )
    except Exception as exc:  # defensive: never return a partially built pack silently
        state.issue(
            "invalid_evidence",
            f"Document pack construction failed safely ({type(exc).__name__}).",
            severity=Severity.CRITICAL,
            blocking=True,
            field_name="pack",
            missing=["valid document extraction"],
        )
        pack = normalize_pack(
            ProcurementPackInput(
                pack_id=pack_id or "pack-documents",
                title=title or "Supplied document pack",
                synthetic=False,
                documents=documents,
                metadata={
                    "source_mode": "uploaded_documents",
                    "extraction_issues": [issue.model_dump(mode="json") for issue in state.issues],
                    "extraction_summary": {"status": "insufficient_evidence"},
                },
            )
        )
        return PackBuildResult(
            status="insufficient_evidence",
            pack=pack,
            issues=state.issues,
            provenance=state.provenance,
            summary={"status": "insufficient_evidence", "error_type": type(exc).__name__},
        )
