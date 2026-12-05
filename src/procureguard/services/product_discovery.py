"""Product Discovery Agent service over a supplied catalog only."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from procureguard.schemas.agents import ProductAlternative, ProductDiscoveryPayload
from procureguard.schemas.common import AgentStatus, FindingStatus, Severity
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import ProcurementPack, ProductCatalogEntry
from procureguard.services.confidence import build_confidence, make_escalation, make_finding
from procureguard.services.evidence import catalog_evidence_id
from procureguard.services.outcome import AgentOutcome


def _decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value.strip())
    except (InvalidOperation, ValueError):
        return None


def _attribute_matches(actual: str, constraint: str) -> bool:
    constraint = constraint.strip()
    actual = actual.strip()
    for operator in (">=", "<=", ">", "<", "="):
        if constraint.startswith(operator):
            expected = constraint[len(operator) :].strip()
            actual_number = _decimal(actual)
            expected_number = _decimal(expected)
            if actual_number is None or expected_number is None:
                return actual.casefold() == expected.casefold()
            if operator == ">=":
                return actual_number >= expected_number
            if operator == "<=":
                return actual_number <= expected_number
            if operator == ">":
                return actual_number > expected_number
            if operator == "<":
                return actual_number < expected_number
            return actual_number == expected_number
    return constraint.casefold() in actual.casefold()


def discover_products(
    pack: ProcurementPack,
    *,
    parameters: dict[str, Any] | None = None,
) -> AgentOutcome:
    """Search only the supplied synthetic or supplied catalog; never invent products."""
    params = parameters or {}
    category = str(params.get("category", "")).strip()
    required_attributes: dict[str, str] = {
        str(key): str(value) for key, value in dict(params.get("required_attributes", {})).items()
    }
    max_price = _decimal(str(params["max_price"])) if params.get("max_price") is not None else None
    query = {
        "category": category,
        **{f"attribute:{key}": value for key, value in required_attributes.items()},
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
            catalog_synthetic=True,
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

    candidates: list[tuple[float, ProductCatalogEntry]] = []
    for entry in catalog.entries:
        if category and entry.category.casefold() != category.casefold():
            continue
        if max_price is not None and (
            entry.reference_price is None or entry.reference_price > max_price
        ):
            continue
        if not required_attributes:
            score = 1.0
        else:
            matched = 0
            for key, constraint in required_attributes.items():
                actual = entry.attributes.get(key)
                if actual is not None and _attribute_matches(actual, constraint):
                    matched += 1
            score = matched / len(required_attributes)
            if matched == 0:
                continue
        candidates.append((round(score, 6), entry))

    candidates.sort(
        key=lambda item: (
            -item[0],
            item[1].reference_price
            if item[1].reference_price is not None
            else Decimal("999999999"),
            item[1].product_id,
        )
    )
    matches = [
        ProductAlternative(
            catalog_id=entry.catalog_id,
            product_id=entry.product_id,
            manufacturer=entry.manufacturer,
            description=entry.description,
            match_score=score,
            reference_price=entry.reference_price,
            currency=entry.currency,
            attributes=entry.attributes,
            synthetic=entry.synthetic and catalog.synthetic,
            evidence_ids=[catalog_evidence_id(catalog.catalog_id, entry.product_id)],
        )
        for score, entry in candidates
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
                status=FindingStatus.PASS,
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
                    "Only supplied catalog entries are returned; no real-world availability is claimed."
                ],
                subject_id=catalog.catalog_id,
            )
        )

    payload = ProductDiscoveryPayload(
        query=query,
        matches=matches,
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
