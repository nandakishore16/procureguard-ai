"""Field-level validation that an extracted fact value is supported by its source.

Evidence-ID validation proves a citation exists. This module proves the claimed
value is actually supported by the cited snippet/content. Numeric, date, unit,
identifier, and technical values use type-aware normalized comparisons instead of
naive substring matching.

Nothing here invents data: an unsupported fact is rejected and reported.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from procureguard.schemas.agents import (
    DocumentIntelligencePayload,
    ExtractedFact,
    FactType,
)
from procureguard.services.evidence import EvidenceLedger, normalize_text

_NUMBER = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

_NUMERIC_FACT_TYPES = frozenset({FactType.PRICE, FactType.QUANTITY})


def _decimals(text: str) -> list[Decimal]:
    values: list[Decimal] = []
    for match in _NUMBER.finditer(text):
        try:
            values.append(Decimal(match.group(0).replace(",", "")))
        except (InvalidOperation, ValueError):
            continue
    return values


def _dates(text: str) -> set[str]:
    values: set[str] = set()
    for match in _ISO_DATE.finditer(text):
        candidate = match.group(1)
        try:
            date.fromisoformat(candidate)
        except ValueError:
            continue
        values.add(candidate)
    return values


def _phrase(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _contains_phrase(value: str, text: str) -> bool:
    phrase = _phrase(value)
    if not phrase:
        return False
    haystack = re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()
    pattern = rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])"
    return re.search(pattern, haystack) is not None


def value_supported_by_text(
    fact_type: FactType,
    value: str,
    normalized_value: str | None,
    source_text: str,
) -> bool:
    """Return whether ``value`` is supported by ``source_text``.

    Args:
        fact_type: Material fact class used to choose the comparison strategy.
        value: Original extracted value.
        normalized_value: Optional normalized value; when present it is preferred.
        source_text: The exact quote or evidence content that should support the value.

    Returns:
        ``True`` only when the source text contains the claimed value under an
        appropriate normalized comparison.
    """
    candidate = (normalized_value or value).strip()
    if not candidate:
        return False
    if fact_type in _NUMERIC_FACT_TYPES:
        claimed = _decimals(candidate) or _decimals(value)
        if not claimed:
            return False
        available = set(_decimals(source_text))
        return all(number in available for number in claimed)
    if fact_type == FactType.DATE:
        claimed_dates = _dates(candidate) or _dates(value)
        return bool(claimed_dates) and claimed_dates <= _dates(source_text)
    # Identifiers, units, standards, suppliers, clauses, and other text values use a
    # word-boundary phrase match on normalized text, which avoids accidental
    # substring matches such as "SYN-1" matching "SYN-10".
    return _contains_phrase(candidate, source_text)


def validate_fact_against_ledger(fact: ExtractedFact, ledger: EvidenceLedger) -> list[str]:
    """Return human-readable reasons a fact is not supported by its cited evidence."""
    reasons: list[str] = []
    records = []
    for evidence_id in fact.evidence_ids:
        record = ledger.get(evidence_id)
        if record is None:
            reasons.append(f"cited evidence {evidence_id!r} is not in the supplied pack")
            continue
        records.append(record)
        if (
            fact.page is not None
            and record.page is not None
            and fact.page != record.page
        ):
            reasons.append(
                f"fact page {fact.page} does not match cited evidence page {record.page}"
            )
    if not records:
        if not reasons:
            reasons.append("fact cites no usable evidence record")
        return reasons

    if fact.source_quote is not None:
        quote = normalize_text(fact.source_quote)
        if not any(quote and quote in normalize_text(record.content) for record in records):
            reasons.append("source quote cannot be matched to the cited evidence content")
            return reasons
        if not value_supported_by_text(
            fact.fact_type, fact.value, fact.normalized_value, fact.source_quote
        ):
            reasons.append("claimed value is not supported by the cited quote")
        return reasons

    if not any(
        value_supported_by_text(
            fact.fact_type, fact.value, fact.normalized_value, record.content
        )
        for record in records
    ):
        reasons.append("claimed value is not supported by the cited evidence content")
    return reasons


def validate_extracted_facts(
    payload: DocumentIntelligencePayload, ledger: EvidenceLedger
) -> list[tuple[str, list[str]]]:
    """Validate every fact in a Document Intelligence payload.

    Returns:
        A list of ``(fact_id, reasons)`` pairs for facts whose cited source does not
        support the claimed value. An empty list means every fact is supported.
    """
    issues: list[tuple[str, list[str]]] = []
    for document in payload.documents:
        for fact in document.facts:
            reasons = validate_fact_against_ledger(fact, ledger)
            if reasons:
                issues.append((fact.fact_id, reasons))
    return issues
