"""Product Discovery Agent service over a supplied catalog only."""

from __future__ import annotations

import operator
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from procureguard.core.errors import AgentInputError
from procureguard.schemas.agents import (
    ComplianceStatus,
    ProductAlternative,
    ProductConstraintAssessment,
    ProductDiscoveryPayload,
    ProductSuitability,
)
from procureguard.schemas.common import AgentStatus, FindingStatus, Severity
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import ProcurementPack, ProductCatalogEntry
from procureguard.services.confidence import build_confidence, make_escalation, make_finding
from procureguard.services.evidence import catalog_evidence_id
from procureguard.services.outcome import AgentOutcome

_OPERATORS = {
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
    "=": operator.eq,
}
_MEASUREMENT = re.compile(r"([+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+))\s*([a-zA-Z%]*)")
_UNITS = {
    "va": ("apparent_power", Decimal("1")),
    "kva": ("apparent_power", Decimal("1000")),
    "mva": ("apparent_power", Decimal("1000000")),
    "w": ("power", Decimal("1")),
    "kw": ("power", Decimal("1000")),
    "v": ("voltage", Decimal("1")),
    "kv": ("voltage", Decimal("1000")),
    "a": ("current", Decimal("1")),
    "ma": ("current", Decimal("0.001")),
    "ms": ("time", Decimal("0.001")),
    "s": ("time", Decimal("1")),
    "min": ("time", Decimal("60")),
    "h": ("time", Decimal("3600")),
    "day": ("time", Decimal("86400")),
    "days": ("time", Decimal("86400")),
    "week": ("time", Decimal("604800")),
    "weeks": ("time", Decimal("604800")),
    "mm": ("length", Decimal("0.001")),
    "cm": ("length", Decimal("0.01")),
    "m": ("length", Decimal("1")),
    "kg": ("mass", Decimal("1")),
    "g": ("mass", Decimal("0.001")),
    "%": ("percent", Decimal("1")),
}


def _decimal(value: str) -> Decimal | None:
    try:
        result = Decimal(value.strip())
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _measurement(value: str, implied_unit: str) -> tuple[Decimal, str] | None:
    match = _MEASUREMENT.fullmatch(value.strip())
    if match is None:
        return None
    unit = match.group(2).casefold() or implied_unit
    dimension, factor = _UNITS.get(unit, (unit, Decimal("1")))
    return Decimal(match.group(1)) * factor, dimension


def _compare(attribute: str, actual: str | None, constraint: str) -> ComplianceStatus:
    if actual is None or not actual.strip():
        return ComplianceStatus.MISSING
    rule = next((prefix for prefix in _OPERATORS if constraint.startswith(prefix)), "=")
    expected = constraint.removeprefix(rule).strip()
    suffix = attribute.rsplit("_", 1)[-1].casefold()
    implied_unit = suffix if suffix in _UNITS else ""
    target = _measurement(expected, implied_unit)
    observed = _measurement(actual, implied_unit)
    if target is not None:
        if observed is None or observed[1] != target[1]:
            return ComplianceStatus.UNCERTAIN
        matched = _OPERATORS[rule](observed[0], target[0])
    elif rule == "=" and expected:
        matched = actual.strip().casefold() == expected.casefold()
    else:
        return ComplianceStatus.UNCERTAIN
    return ComplianceStatus.COMPLIANT if matched else ComplianceStatus.NON_COMPLIANT


def _attributes(parameters: dict[str, Any], name: str) -> dict[str, str]:
    value = parameters.get(name, {})
    if not isinstance(value, dict) or any(
        not isinstance(key, str)
        or not key.strip()
        or not isinstance(constraint, str)
        or not constraint.strip()
        for key, constraint in value.items()
    ):
        raise AgentInputError(f"{name} must map nonempty attribute names to string criteria")
    return {key.strip(): constraint.strip() for key, constraint in value.items()}


def _assess_entry(
    entry: ProductCatalogEntry,
    *,
    evidence_id: str,
    required: dict[str, str],
    optional: dict[str, str],
    synthetic: bool,
) -> ProductAlternative:
    constraints = [
        ProductConstraintAssessment(
            attribute=attribute,
            criterion=criterion,
            actual=entry.attributes.get(attribute),
            mandatory=mandatory,
            status=_compare(attribute, entry.attributes.get(attribute), criterion),
            evidence_ids=[evidence_id],
        )
        for mandatory, attributes in ((True, required), (False, optional))
        for attribute, criterion in attributes.items()
    ]
    mandatory_statuses = {item.status for item in constraints if item.mandatory}
    satisfied = sum(item.status == ComplianceStatus.COMPLIANT for item in constraints)
    if ComplianceStatus.NON_COMPLIANT in mandatory_statuses:
        suitability = ProductSuitability.FAILED
    elif mandatory_statuses & {ComplianceStatus.UNCERTAIN, ComplianceStatus.MISSING}:
        suitability = ProductSuitability.INSUFFICIENT_EVIDENCE
    elif not required or satisfied < len(constraints):
        suitability = ProductSuitability.PARTIAL
    else:
        suitability = ProductSuitability.SUITABLE
    return ProductAlternative(
        catalog_id=entry.catalog_id,
        product_id=entry.product_id,
        manufacturer=entry.manufacturer,
        description=entry.description,
        match_score=round(satisfied / len(constraints), 6) if constraints else 1.0,
        suitability=suitability,
        constraints=constraints,
        reference_price=entry.reference_price,
        currency=entry.currency,
        attributes=entry.attributes,
        synthetic=entry.synthetic and synthetic,
        evidence_ids=[evidence_id],
    )


def discover_products(
    pack: ProcurementPack,
    *,
    parameters: dict[str, Any] | None = None,
) -> AgentOutcome:
    """Search only the supplied synthetic or supplied catalog; never invent products."""
    params = parameters or {}
    category = str(params.get("category", "")).strip()
    required_attributes = _attributes(params, "required_attributes")
    optional_attributes = _attributes(params, "optional_attributes")
    if required_attributes.keys() & optional_attributes.keys():
        raise AgentInputError("an attribute cannot be both mandatory and optional")
    max_price = _decimal(str(params["max_price"])) if params.get("max_price") is not None else None
    if params.get("max_price") is not None and (max_price is None or max_price < 0):
        raise AgentInputError("max_price must be a finite nonnegative amount")
    query = {
        "category": category,
        **{f"attribute:{key}": value for key, value in required_attributes.items()},
        **{f"optional:{key}": value for key, value in optional_attributes.items()},
    }
    if max_price is not None:
        query["max_price"] = str(max_price)

    escalations = []
    findings = []
    catalog = pack.catalog
    if catalog is None or not catalog.entries:
        escalations.append(
            make_escalation(
                code=EscalationCode.NO_CATALOG_MATCH,
                subject=pack.pack_id,
                message="No product catalog was supplied; alternatives cannot be discovered.",
                severity=Severity.MEDIUM,
                missing_evidence=["product catalog"],
                blocking=False,
                evidence_ids=[],
            )
        )
        payload = ProductDiscoveryPayload(
            query=query,
            matches=[],
            catalog_synthetic=pack.synthetic,
            no_match_reason="No product catalog was supplied.",
        )
        return AgentOutcome(
            status=AgentStatus.INSUFFICIENT_EVIDENCE,
            summary="No catalog supplied; no alternatives discovered.",
            payload=payload.model_dump(mode="json"),
            escalations=escalations,
            confidence=build_confidence(
                source_completeness=0.0,
                extraction_quality=1.0,
                rule_coverage=0.0,
                cross_source_consistency=1.0,
            ),
        )

    assessments = [
        _assess_entry(
            entry,
            evidence_id=catalog_evidence_id(catalog.catalog_id, entry.product_id),
            required=required_attributes,
            optional=optional_attributes,
            synthetic=catalog.synthetic,
        )
        for entry in catalog.entries
        if (not category or entry.category.casefold() == category.casefold())
        and (
            max_price is None
            or (
                entry.reference_price is not None
                and entry.currency == pack.currency
                and entry.reference_price <= max_price
            )
        )
    ]
    assessments.sort(
        key=lambda item: (
            -item.match_score,
            item.reference_price is None,
            item.reference_price or Decimal("0"),
            item.product_id,
        )
    )
    matches = [
        item
        for item in assessments
        if item.suitability in {ProductSuitability.SUITABLE, ProductSuitability.PARTIAL}
    ]

    if not matches:
        escalations.append(
            make_escalation(
                code=EscalationCode.NO_CATALOG_MATCH,
                subject=pack.pack_id,
                message=(
                    "No supplied catalog product matches the requested category and attribute "
                    "constraints. No product was invented."
                ),
                severity=Severity.MEDIUM,
                missing_evidence=["matching catalog product"],
                blocking=False,
                evidence_ids=[
                    catalog_evidence_id(catalog.catalog_id, catalog.entries[0].product_id)
                ],
            )
        )
    else:
        findings.append(
            make_finding(
                agent="product_discovery",
                key=f"catalog:{catalog.catalog_id}",
                category="product_discovery",
                status=(
                    FindingStatus.PASS
                    if all(match.suitability == ProductSuitability.SUITABLE for match in matches)
                    else FindingStatus.UNKNOWN
                ),
                statement=(
                    f"Found {len(matches)} supplied catalog match(es) for the query. "
                    f"Catalog is {'synthetic' if catalog.synthetic else 'supplied'} data."
                ),
                evidence_ids=[evidence for match in matches for evidence in match.evidence_ids],
                confidence=build_confidence(
                    source_completeness=1.0,
                    extraction_quality=1.0,
                    rule_coverage=(
                        sum(match.match_score for match in matches) / len(matches)
                        if matches
                        else 0.0
                    ),
                    cross_source_consistency=1.0,
                ),
                assumptions=[
                    "Suitability covers the requested catalog attributes only."
                    " Verify full specifications and availability before selection."
                ],
                subject_id=catalog.catalog_id,
            )
        )

    payload = ProductDiscoveryPayload(
        query=query,
        matches=matches,
        assessments=assessments,
        catalog_synthetic=catalog.synthetic,
        no_match_reason=None if matches else "No supplied catalog entry matched the query.",
    )
    return AgentOutcome(
        status=AgentStatus.OK if matches else AgentStatus.INSUFFICIENT_EVIDENCE,
        summary=(
            f"Discovered {len(matches)} catalog alternative(s); catalog_synthetic="
            f"{catalog.synthetic}."
        ),
        payload=payload.model_dump(mode="json"),
        findings=findings,
        escalations=escalations,
        confidence=build_confidence(
            source_completeness=1.0 if matches else 0.0,
            extraction_quality=1.0,
            rule_coverage=(
                sum(match.match_score for match in matches) / len(matches) if matches else 0.0
            ),
            cross_source_consistency=1.0,
        ),
    )
