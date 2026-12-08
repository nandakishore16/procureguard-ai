"""Document Intelligence Agent service.

Deterministic extraction is the default. An optional Gemini structured-extraction
path is used only when explicitly requested and configured. Every material fact cites
a page evidence ID, and every model quote must be matchable to supplied page text.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import Field, ValidationError

from procureguard.config import Settings, get_settings
from procureguard.core.errors import (
    ModelNotConfiguredError,
    ModelOutputInvalidError,
    ModelRequestError,
)
from procureguard.schemas.agents import (
    DocumentExtraction,
    DocumentIntelligencePayload,
    ExtractedFact,
    FactType,
)
from procureguard.schemas.common import AgentStatus, FindingStatus, Severity, StrictModel
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import ProcurementDocument, ProcurementPack
from procureguard.services.confidence import build_confidence, make_escalation, make_finding
from procureguard.services.evidence import page_evidence_id
from procureguard.services.fact_validation import value_supported_by_text
from procureguard.services.gemini import GeminiStructuredExtractor, StructuredExtractor
from procureguard.services.outcome import AgentOutcome

PROMPT_VERSION = "di-extract-v1.0"

_SYSTEM_INSTRUCTION = (
    "You extract procurement facts from supplied text only. Never invent vendors, "
    "product identifiers, prices, dates, clauses, or citations. Return only facts "
    "whose quote is an exact substring of the supplied page text. If a field is "
    "missing, omit it rather than guessing."
)


class ModelFact(StrictModel):
    """One model-extracted fact validated against supplied page text."""

    fact_type: FactType
    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    page: int = Field(ge=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class ModelFactsPayload(StrictModel):
    """Structured-output schema requested from Gemini."""

    facts: list[ModelFact] = Field(default_factory=list)


def _norm_text(value: str) -> str:
    return value.strip()


def _norm_product(value: str) -> str:
    return value.strip().upper()


def _norm_decimal(value: str) -> str | None:
    try:
        return str(Decimal(value.replace(",", "")))
    except (InvalidOperation, ValueError):
        return None


def _norm_money(value: str) -> str | None:
    normalized = _norm_decimal(value)
    if normalized is None:
        return None
    return str(Decimal(normalized).quantize(Decimal("0.01")))


def _norm_int(value: str) -> str | None:
    normalized = _norm_decimal(value)
    if normalized is None:
        return None
    try:
        return str(int(Decimal(normalized)))
    except (InvalidOperation, ValueError):
        return None


@dataclass(frozen=True)
class _Pattern:
    fact_type: FactType
    label: str
    regex: re.Pattern[str]
    normalizer: Callable[[str], str | None] = _norm_text


_PATTERNS: tuple[_Pattern, ...] = (
    _Pattern(FactType.SUPPLIER, "supplier", re.compile(r"(?im)^\s*Supplier:\s*(.+?)\s*$")),
    _Pattern(FactType.OTHER, "quotation_id", re.compile(r"(?im)^\s*Quotation:\s*(\S+)")),
    _Pattern(
        FactType.PRODUCT,
        "product_code",
        re.compile(r"(?i)\bproduct:?\s+(SYN-[A-Z0-9-]+)"),
        _norm_product,
    ),
    _Pattern(
        FactType.QUANTITY,
        "quantity",
        re.compile(r"(?i)\bquantity\s+([0-9][0-9,]*(?:\.[0-9]+)?)"),
        _norm_decimal,
    ),
    _Pattern(
        FactType.UNIT, "unit", re.compile(r"(?i)\bunit\s+(ea|lot|set|kg|m2|m3|mm|kva|kw|a)\b")
    ),
    _Pattern(
        FactType.PRICE,
        "unit_price",
        re.compile(r"(?i)\bunit price\s+(?:USD\s*)?\$?\s*([0-9][0-9,]*(?:\.[0-9]{2})?)"),
        _norm_money,
    ),
    _Pattern(
        FactType.DATE,
        "issued_date",
        re.compile(r"(?i)\bIssued date:\s*([0-9]{4}-[0-9]{2}-[0-9]{2})"),
    ),
    _Pattern(
        FactType.DATE,
        "required_on_site_date",
        re.compile(r"(?i)\bRequired on site date:\s*([0-9]{4}-[0-9]{2}-[0-9]{2})"),
    ),
    _Pattern(
        FactType.DATE,
        "delivery_date",
        re.compile(r"(?i)\bDelivery date:\s*([0-9]{4}-[0-9]{2}-[0-9]{2})"),
    ),
    _Pattern(
        FactType.STANDARD,
        "standard",
        re.compile(r"(?i)\b(UL\s+\d+|IBC\s+\d{4}|IEEE\s+[A-Z0-9.]+|NEC\s+\d+)\b"),
    ),
    _Pattern(FactType.CLAUSE, "clause", re.compile(r"(?im)^\s*(Clause\s+[0-9A-Z]+:.*)$")),
    _Pattern(FactType.CLAUSE, "requirement", re.compile(r"(?im)^\s*(RQ-[0-9]+:.*)$")),
    _Pattern(
        FactType.OTHER,
        "delivery_weeks",
        re.compile(r"(?im)^\s*Delivery:\s*(\d+)\s*weeks?"),
        _norm_int,
    ),
    _Pattern(FactType.OTHER, "currency", re.compile(r"(?im)^\s*Currency:\s*([A-Z]{3})")),
)

_EXPECTED_LABELS: dict[str, tuple[str, ...]] = {
    "rfq": ("required_on_site_date", "product_code", "quantity", "unit"),
    "supplier_quotation": (
        "supplier",
        "issued_date",
        "product_code",
        "quantity",
        "unit_price",
        "delivery_weeks",
    ),
    "technical_specification": ("requirement",),
}

_NON_BLOCKING_MISSING = {"unit_price", "delivery_date", "currency"}


def _normalize_model_value(fact_type: FactType, value: str) -> str:
    if fact_type == FactType.PRICE:
        return _norm_money(value) or value.strip()
    if fact_type == FactType.QUANTITY:
        return _norm_decimal(value) or value.strip()
    if fact_type == FactType.PRODUCT:
        return _norm_product(value)
    return value.strip()


def _extract_page_facts(
    document: ProcurementDocument, page_text: str, page: int
) -> tuple[list[ExtractedFact], list[str]]:
    page_evidence = page_evidence_id(document.document_id, page)
    facts: list[ExtractedFact] = []
    rejected: list[str] = []
    counter = 0
    for pattern in _PATTERNS:
        for match in pattern.regex.finditer(page_text):
            raw = match.group(1) if match.groups() else match.group(0)
            value = pattern.normalizer(raw)
            if value is None:
                continue
            quote = match.group(0).strip()
            if not value_supported_by_text(pattern.fact_type, raw.strip(), value, quote):
                rejected.append(
                    f"deterministic value for {pattern.label!r} is not supported by its "
                    "source sentence"
                )
                continue
            counter += 1
            facts.append(
                ExtractedFact(
                    fact_id=f"fact:{document.document_id}:p{page}:{pattern.label}:{counter}",
                    fact_type=pattern.fact_type,
                    label=pattern.label,
                    value=raw.strip(),
                    normalized_value=value,
                    document_id=document.document_id,
                    evidence_ids=[page_evidence],
                    page=page,
                    source_quote=quote,
                )
            )
    return facts, rejected


def _model_facts_for_document(
    document: ProcurementDocument,
    extractor: StructuredExtractor,
) -> tuple[list[ExtractedFact], list[str], float | None, Any]:
    prompt_parts = [
        f"Document ID: {document.document_id}",
        f"Document type: {document.document_type}",
        f"Title: {document.title}",
    ]
    for page in document.pages:
        prompt_parts.append(f"\n--- PAGE {page.page_number} ---\n{page.text}")
    result = extractor.extract(
        prompt="\n".join(prompt_parts),
        schema=ModelFactsPayload,
        system_instruction=_SYSTEM_INSTRUCTION,
        prompt_version=PROMPT_VERSION,
    )
    payload = ModelFactsPayload.model_validate(result.payload)
    page_text = {page.page_number: page.text for page in document.pages}
    facts: list[ExtractedFact] = []
    rejected: list[str] = []
    signals: list[float] = []
    for index, fact in enumerate(payload.facts, start=1):
        source_text = page_text.get(fact.page)
        if source_text is None:
            rejected.append(f"model fact references missing page {fact.page}")
            continue
        if fact.quote.casefold() not in source_text.casefold():
            rejected.append(f"model quote cannot be matched on page {fact.page}")
            continue
        normalized = _normalize_model_value(fact.fact_type, fact.value)
        if not value_supported_by_text(fact.fact_type, fact.value, normalized, fact.quote):
            rejected.append(
                f"model value for {fact.label!r} is not supported by the cited quote "
                f"on page {fact.page}"
            )
            continue
        facts.append(
            ExtractedFact(
                fact_id=f"fact:{document.document_id}:model:{index}",
                fact_type=fact.fact_type,
                label=fact.label,
                value=fact.value,
                normalized_value=normalized,
                document_id=document.document_id,
                evidence_ids=[page_evidence_id(document.document_id, fact.page)],
                page=fact.page,
                source_quote=fact.quote,
            )
        )
        if fact.confidence is not None:
            signals.append(fact.confidence)
    average_signal = sum(signals) / len(signals) if signals else None
    return facts, rejected, average_signal, result


def extract_documents(
    pack: ProcurementPack,
    *,
    use_model: bool = False,
    extractor: StructuredExtractor | None = None,
    settings: Settings | None = None,
) -> AgentOutcome:
    """Extract evidence-backed facts from all supplied documents."""
    findings = []
    escalations = []
    contradictions = []
    document_results: list[DocumentExtraction] = []
    all_facts: list[ExtractedFact] = []
    missing_information: list[str] = []
    rejected_model_facts = 0
    model_signals: list[float] = []
    model_results: list[Any] = []

    if not pack.documents:
        escalations.append(
            make_escalation(
                code=EscalationCode.MISSING_DOCUMENT,
                subject=pack.pack_id,
                message="No procurement documents were supplied; extraction cannot proceed.",
                severity=Severity.CRITICAL,
                missing_evidence=["procurement documents"],
                evidence_ids=[],
            )
        )

    resolved_settings = settings or get_settings()
    resolved_extractor = extractor
    if use_model and resolved_extractor is None:
        resolved_extractor = GeminiStructuredExtractor(resolved_settings)

    expected_total = 0
    expected_found = 0
    total_facts = 0
    valid_facts = 0
    rejected_total = 0

    for document in pack.documents:
        if not document.pages:
            escalations.append(
                make_escalation(
                    code=EscalationCode.MISSING_PAGE,
                    subject=document.document_id,
                    message=(
                        f"Document {document.document_id} contains no pages; no fact can be "
                        "extracted or cited."
                    ),
                    severity=Severity.HIGH,
                    missing_evidence=[f"pages for {document.document_id}"],
                    evidence_ids=[],
                )
            )
            document_results.append(
                DocumentExtraction(
                    document_id=document.document_id,
                    document_type=document.document_type,
                    title=document.title,
                    page_count=0,
                    facts=[],
                    missing_fields=["pages"],
                    evidence_ids=[],
                )
            )
            continue

        facts: list[ExtractedFact] = []
        document_rejected = 0
        for page in document.pages:
            page_facts, page_rejected = _extract_page_facts(
                document, page.text, page.page_number
            )
            facts.extend(page_facts)
            document_rejected += len(page_rejected)

        if use_model and resolved_extractor is not None:
            try:
                model_facts, rejected, signal, result = _model_facts_for_document(
                    document, resolved_extractor
                )
            except (ValidationError, ValueError, TypeError, ModelOutputInvalidError):
                model_results.append(
                    {
                        "model": resolved_settings.gemini_model,
                        "prompt_version": PROMPT_VERSION,
                        "input_tokens": None,
                        "output_tokens": None,
                        "error": "model output failed validation",
                        "error_code": "model_output_invalid",
                        "attempted": True,
                        "succeeded": False,
                    }
                )
                escalations.append(
                    make_escalation(
                        code=EscalationCode.MODEL_OUTPUT_REJECTED,
                        subject=document.document_id,
                        message=(
                            f"Structured model output for {document.document_id} failed "
                            "validation and was not used."
                        ),
                        severity=Severity.HIGH,
                        missing_evidence=["valid structured model output"],
                        blocking=False,
                        evidence_ids=[],
                    )
                )
                rejected_model_facts += 1
            except ModelNotConfiguredError:
                raise
            except ModelRequestError as exc:
                # Model was configured and a request was attempted, but provider/request failed.
                # Record the failed attempt (no fabricated tokens/cost) and surface a safe message.
                model_results.append(
                    {
                        "model": resolved_settings.gemini_model,
                        "prompt_version": PROMPT_VERSION,
                        "input_tokens": None,
                        "output_tokens": None,
                        "error": exc.message,
                        "error_code": exc.code.value,
                        "attempted": True,
                        "succeeded": False,
                    }
                )
                escalations.append(
                    make_escalation(
                        code=EscalationCode.MODEL_OUTPUT_REJECTED,
                        subject=document.document_id,
                        message=(
                            f"Gemini-assisted extraction was attempted for {document.document_id} "
                            f"but failed safely: {exc.message}"
                        ),
                        severity=Severity.HIGH,
                        missing_evidence=[
                            "successful model extraction (or run deterministic mode)"
                        ],
                        blocking=False,
                        evidence_ids=[],
                    )
                )
                rejected_model_facts += 1
            else:
                model_results.append(result)
                if signal is not None:
                    model_signals.append(signal)
                existing = {
                    (fact.fact_type, fact.normalized_value, tuple(fact.evidence_ids))
                    for fact in facts
                }
                for fact in model_facts:
                    key = (fact.fact_type, fact.normalized_value, tuple(fact.evidence_ids))
                    if key not in existing:
                        facts.append(fact)
                        existing.add(key)
                for reason in rejected:
                    rejected_model_facts += 1
                    document_rejected += 1
                    escalations.append(
                        make_escalation(
                            code=EscalationCode.INVALID_EVIDENCE,
                            subject=f"{document.document_id}:{reason}",
                            message=f"Rejected a model fact for {document.document_id}: {reason}.",
                            severity=Severity.MEDIUM,
                            missing_evidence=[reason],
                            blocking=False,
                            evidence_ids=[],
                        )
                    )

        labels = {fact.label for fact in facts}
        expected = _EXPECTED_LABELS.get(document.document_type, ())
        missing_labels = [label for label in expected if label not in labels]
        missing_information.extend(f"{document.document_id}:{label}" for label in missing_labels)
        expected_total += len(expected)
        expected_found += len(expected) - len(missing_labels)

        for label in missing_labels:
            escalations.append(
                make_escalation(
                    code=EscalationCode.MISSING_FIELD,
                    subject=f"{document.document_id}:{label}",
                    message=(
                        f"Required field {label!r} was not found in document "
                        f"{document.document_id}; it is marked unknown."
                    ),
                    severity=Severity.MEDIUM,
                    missing_evidence=[f"{document.document_id}:{label}"],
                    blocking=label not in _NON_BLOCKING_MISSING,
                    evidence_ids=[],
                )
            )

        page_evidence_ids = [
            page_evidence_id(document.document_id, page.page_number) for page in document.pages
        ]
        extraction = DocumentExtraction(
            document_id=document.document_id,
            document_type=document.document_type,
            title=document.title,
            page_count=len(document.pages),
            table_count=sum(len(page.tables) for page in document.pages),
            facts=facts,
            missing_fields=missing_labels,
            evidence_ids=page_evidence_ids,
        )
        document_results.append(extraction)
        all_facts.extend(facts)
        total_facts += len(facts)
        valid_facts += sum(1 for fact in facts if fact.evidence_ids)
        rejected_total += document_rejected

        extraction_quality = (
            len(facts) / (len(facts) + document_rejected)
            if (facts or document_rejected)
            else 0.0
        )
        doc_confidence = build_confidence(
            source_completeness=(
                (len(expected) - len(missing_labels)) / len(expected)
                if expected
                else (1.0 if facts else 0.0)
            ),
            extraction_quality=extraction_quality,
            rule_coverage=1.0 if facts else 0.0,
            cross_source_consistency=max(0.0, 1.0 - 0.25 * document_rejected),
        )
        if facts:
            findings.append(
                make_finding(
                    agent="document_intelligence",
                    key=f"{document.document_id}:extraction",
                    category="document_extraction",
                    status=FindingStatus.PASS,
                    statement=(
                        f"Extracted {len(facts)} evidence-backed facts from "
                        f"{document.document_id} ({len(document.pages)} pages, "
                        f"{extraction.table_count} tables)."
                    ),
                    evidence_ids=page_evidence_ids,
                    confidence=doc_confidence,
                    limitations=(
                        [f"Missing fields: {', '.join(missing_labels)}"] if missing_labels else []
                    ),
                    subject_id=document.document_id,
                )
            )
        elif page_evidence_ids:
            findings.append(
                make_finding(
                    agent="document_intelligence",
                    key=f"{document.document_id}:empty",
                    category="document_extraction",
                    status=FindingStatus.UNKNOWN,
                    statement=f"No supported facts were extracted from {document.document_id}.",
                    evidence_ids=page_evidence_ids,
                    confidence=doc_confidence,
                    subject_id=document.document_id,
                )
            )

    average_signal = sum(model_signals) / len(model_signals) if model_signals else None
    overall_extraction_quality = (
        valid_facts / (valid_facts + rejected_total) if (valid_facts or rejected_total) else 0.0
    )
    overall_rule_coverage = valid_facts / total_facts if total_facts else 0.0
    overall_confidence = build_confidence(
        source_completeness=(expected_found / expected_total if expected_total else 1.0),
        extraction_quality=overall_extraction_quality,
        rule_coverage=overall_rule_coverage,
        cross_source_consistency=max(
            0.0,
            1.0 - 0.2 * rejected_model_facts - 0.05 * (rejected_total - rejected_model_facts),
        ),
        model_signal=average_signal,
    )

    if any(escalation.blocking for escalation in escalations):
        status = AgentStatus.ESCALATED
    elif escalations:
        status = AgentStatus.INSUFFICIENT_EVIDENCE
    else:
        status = AgentStatus.OK

    model_result = None
    if model_results:

        def _get(obj, name):
            return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)

        successful = [r for r in model_results if not (isinstance(r, dict) and r.get("error"))]
        token_source = successful
        input_tokens = (
            sum(_get(r, "input_tokens") for r in token_source)
            if token_source and all(_get(r, "input_tokens") is not None for r in token_source)
            else None
        )
        output_tokens = (
            sum(_get(r, "output_tokens") for r in token_source)
            if token_source and all(_get(r, "output_tokens") is not None for r in token_source)
            else None
        )
        last = model_results[-1]
        model_result = {
            "model": _get(last, "model"),
            "prompt_version": _get(last, "prompt_version"),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
        if isinstance(last, dict) and last.get("error"):
            model_result["error"] = last.get("error")
            model_result["error_code"] = last.get("error_code")

    model_attempted = bool(model_results)
    model_succeeded = any(not (isinstance(r, dict) and r.get("error")) for r in model_results)
    model_failed = any(isinstance(r, dict) and r.get("error") for r in model_results)

    # Reflect actual model usage in the payload. Attempted is distinct from
    # succeeded: a rejected/failed call must remain visible in telemetry.
    payload = DocumentIntelligencePayload(
        documents=document_results,
        fact_count=len(all_facts),
        missing_information=missing_information,
        model_used=model_succeeded,
        model_attempted=model_attempted,
        model_succeeded=model_succeeded,
        model_failed=model_failed,
    )

    return AgentOutcome(
        status=status,
        summary=(
            f"Extracted {len(all_facts)} facts from {len(pack.documents)} documents; "
            f"{len(escalations)} escalations."
        ),
        payload=payload.model_dump(mode="json"),
        findings=findings,
        escalations=escalations,
        contradictions=contradictions,
        confidence=overall_confidence,
        model_result=model_result,
        model_calls=len(model_results),
        model_attempted=model_attempted,
        model_succeeded=model_succeeded,
        model_failed=model_failed,
    )
