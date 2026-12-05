"""Bid Leveling Agent service with deterministic Decimal arithmetic."""

from __future__ import annotations

from decimal import Decimal

from procureguard.schemas.agents import BidEvaluation, BidLevelingPayload, BidLineEvaluation
from procureguard.schemas.common import AgentStatus, FindingStatus, Severity
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import ProcurementPack, SupplierQuotation
from procureguard.services.confidence import build_confidence, make_escalation, make_finding
from procureguard.services.evidence import (
    exclusion_evidence_id,
    quote_delivery_evidence_id,
    quote_freight_evidence_id,
    quote_line_evidence_id,
    quote_tax_evidence_id,
)
from procureguard.services.outcome import AgentOutcome

_MONEY_QUANTUM = Decimal("0.01")


def _money(value: Decimal | None) -> Decimal:
    return (value or Decimal("0")).quantize(_MONEY_QUANTUM)


def _incompatible_line_units(quotations: list[SupplierQuotation]) -> dict[str, set[str]]:
    units: dict[str, set[str]] = {}
    for quotation in quotations:
        for line in quotation.line_items:
            if not line.included:
                continue
            units.setdefault(line.line_id, set()).add(line.unit.casefold())
    return {line_id: values for line_id, values in units.items() if len(values) > 1}


def evaluate_bids(pack: ProcurementPack) -> AgentOutcome:
    """Normalize quotations, compute evaluated landed totals, and rank eligible bids."""
    findings = []
    escalations = []
    evaluations: list[BidEvaluation] = []
    assumptions = [
        "Freight is added only when it is not already included in quoted line prices.",
        "Tax is applied to the priced subtotal only when it is not already included.",
        "Explicitly excluded scope is added at its stated estimated cost for comparability.",
        "Only bids with complete prices, compatible units, and matching currency are ranked.",
    ]

    if not pack.quotations:
        escalations.append(
            make_escalation(
                code=EscalationCode.NO_ELIGIBLE_SUPPLIER,
                subject=pack.pack_id,
                message="No supplier quotations were supplied; bid leveling cannot proceed.",
                severity=Severity.CRITICAL,
                missing_evidence=["supplier quotations"],
                evidence_ids=[],
            )
        )
        payload = BidLevelingPayload(currency=pack.currency, assumptions=assumptions)
        return AgentOutcome(
            status=AgentStatus.ESCALATED,
            summary="No quotations supplied; no bid can be evaluated.",
            payload=payload.model_dump(mode="json"),
            escalations=escalations,
            confidence=build_confidence(
                source_completeness=0.0,
                extraction_quality=1.0,
                rule_coverage=0.0,
                cross_source_consistency=1.0,
            ),
        )

    incompatible_units = _incompatible_line_units(pack.quotations)
    total_checks = 0
    supported_checks = 0

    for quotation in pack.quotations:
        reasons: list[str] = []
        line_evaluations: list[BidLineEvaluation] = []
        evidence_ids: list[str] = []
        subtotal = Decimal("0")
        quote_blocking = False

        if quotation.currency != pack.currency:
            quote_blocking = True
            reasons.append(
                f"Currency {quotation.currency} does not match pack currency {pack.currency}."
            )
            escalations.append(
                make_escalation(
                    code=EscalationCode.CURRENCY_MISMATCH,
                    subject=quotation.quotation_id,
                    message=(
                        f"Quotation {quotation.quotation_id} is in {quotation.currency}, "
                        f"but the pack requires {pack.currency}; it cannot be compared."
                    ),
                    severity=Severity.HIGH,
                    missing_evidence=[f"quotation in {pack.currency}"],
                    evidence_ids=[quote_delivery_evidence_id(quotation.quotation_id)],
                )
            )

        for line in quotation.line_items:
            total_checks += 1
            line_evidence = quote_line_evidence_id(quotation.quotation_id, line.line_id)
            evidence_ids.append(line_evidence)
            extended: Decimal | None = None
            if line.included:
                if line.unit_price is None:
                    reasons.append(f"Line {line.line_id} has no unit price.")
                    quote_blocking = True
                    escalations.append(
                        make_escalation(
                            code=EscalationCode.MISSING_PRICE,
                            subject=f"{quotation.quotation_id}:{line.line_id}",
                            message=(
                                f"Quotation {quotation.quotation_id} line {line.line_id} "
                                "has no unit price; no value was invented."
                            ),
                            severity=Severity.HIGH,
                            missing_evidence=[
                                f"unit price for {quotation.quotation_id}/{line.line_id}"
                            ],
                            evidence_ids=[line_evidence],
                        )
                    )
                else:
                    extended = _money(line.quantity * line.unit_price)
                    subtotal += extended
                    supported_checks += 1
                if line.line_id in incompatible_units:
                    quote_blocking = True
                    reasons.append(
                        f"Line {line.line_id} uses incompatible units across quotations."
                    )
                    escalations.append(
                        make_escalation(
                            code=EscalationCode.INCOMPATIBLE_UNITS,
                            subject=f"{quotation.quotation_id}:{line.line_id}",
                            message=(
                                f"Line {line.line_id} uses {line.unit!r}, which differs from "
                                "another quotation. Normalize units before ranking."
                            ),
                            severity=Severity.HIGH,
                            missing_evidence=["compatible normalized unit"],
                            evidence_ids=[line_evidence],
                        )
                    )
            line_evaluations.append(
                BidLineEvaluation(
                    line_id=line.line_id,
                    description=line.description,
                    quantity=line.quantity,
                    unit=line.unit,
                    unit_price=line.unit_price,
                    extended_price=extended,
                    included=line.included,
                    evidence_ids=[line_evidence],
                )
            )

        subtotal = _money(subtotal)
        if quotation.tax_included:
            tax = Decimal("0.00")
        elif quotation.tax_rate is None:
            quote_blocking = True
            reasons.append("Tax terms are ambiguous.")
            escalations.append(
                make_escalation(
                    code=EscalationCode.AMBIGUOUS_SCOPE,
                    subject=f"{quotation.quotation_id}:tax",
                    message=(
                        f"Quotation {quotation.quotation_id} does not state whether tax is "
                        "included and provides no tax rate."
                    ),
                    severity=Severity.HIGH,
                    missing_evidence=["tax inclusion or tax rate"],
                    evidence_ids=[quote_tax_evidence_id(quotation.quotation_id)],
                )
            )
            tax = Decimal("0.00")
        else:
            tax = _money(subtotal * quotation.tax_rate)

        if quotation.freight_included:
            freight = Decimal("0.00")
        elif quotation.freight_cost is None:
            quote_blocking = True
            reasons.append("Freight terms are ambiguous.")
            escalations.append(
                make_escalation(
                    code=EscalationCode.AMBIGUOUS_SCOPE,
                    subject=f"{quotation.quotation_id}:freight",
                    message=(
                        f"Quotation {quotation.quotation_id} does not state whether freight is "
                        "included and provides no freight cost."
                    ),
                    severity=Severity.HIGH,
                    missing_evidence=["freight inclusion or freight cost"],
                    evidence_ids=[quote_freight_evidence_id(quotation.quotation_id)],
                )
            )
            freight = Decimal("0.00")
        else:
            freight = _money(quotation.freight_cost)

        exclusions_cost = Decimal("0.00")
        for exclusion in quotation.exclusions:
            exclusion_evidence = exclusion_evidence_id(
                quotation.quotation_id, exclusion.exclusion_id
            )
            evidence_ids.append(exclusion_evidence)
            if exclusion.estimated_cost is None:
                quote_blocking = True
                reasons.append(f"Exclusion {exclusion.exclusion_id} has no estimated cost.")
                escalations.append(
                    make_escalation(
                        code=EscalationCode.MISSING_PRICE,
                        subject=f"{quotation.quotation_id}:{exclusion.exclusion_id}",
                        message=(
                            f"Exclusion {exclusion.exclusion_id} has no estimated cost, so "
                            "the evaluated total cannot be reconciled."
                        ),
                        severity=Severity.HIGH,
                        missing_evidence=[f"cost for exclusion {exclusion.exclusion_id}"],
                        evidence_ids=[exclusion_evidence],
                    )
                )
            else:
                exclusions_cost += exclusion.estimated_cost

        if not any(line.included for line in quotation.line_items):
            quote_blocking = True
            reasons.append("No included priced line items.")

        if any(reason for reason in reasons if "no unit price" in reason.lower()):
            pass

        evidence_ids.extend(
            [
                quote_delivery_evidence_id(quotation.quotation_id),
                quote_freight_evidence_id(quotation.quotation_id),
                quote_tax_evidence_id(quotation.quotation_id),
            ]
        )
        evaluated_total = _money(subtotal + tax + freight + _money(exclusions_cost))
        eligible = not quote_blocking and subtotal > Decimal("0")
        if not eligible and not reasons:
            reasons.append("Quotation is not commercially complete.")

        evaluation = BidEvaluation(
            quotation_id=quotation.quotation_id,
            supplier_id=quotation.supplier_id,
            supplier_name=quotation.supplier_name,
            currency=quotation.currency,
            eligible=eligible,
            lines=line_evaluations,
            subtotal=subtotal,
            freight_cost=freight,
            tax_cost=tax,
            exclusions_cost=_money(exclusions_cost),
            evaluated_total=evaluated_total,
            delivery_weeks=quotation.delivery_weeks,
            disqualification_reasons=reasons,
            assumptions=assumptions if eligible else [],
            evidence_ids=list(dict.fromkeys(evidence_ids)),
        )
        evaluations.append(evaluation)

        confidence = build_confidence(
            source_completeness=(
                sum(
                    1
                    for line in line_evaluations
                    if line.unit_price is not None or not line.included
                )
                / max(len(line_evaluations), 1)
            ),
            extraction_quality=1.0,
            rule_coverage=0.0 if reasons else 1.0,
            cross_source_consistency=1.0,
        )
        findings.append(
            make_finding(
                agent="bid_leveling",
                key=f"{quotation.quotation_id}:evaluation",
                category="commercial_evaluation",
                status=FindingStatus.PASS if eligible else FindingStatus.UNKNOWN,
                statement=(
                    f"{quotation.supplier_name}: evaluated total {evaluated_total} "
                    f"{quotation.currency} "
                    + (
                        f"(subtotal {subtotal}, tax {tax}, freight {freight}, "
                        f"exclusions {_money(exclusions_cost)})."
                        if eligible
                        else "is not rankable: " + "; ".join(reasons)
                    )
                ),
                evidence_ids=evaluation.evidence_ids,
                confidence=confidence,
                assumptions=assumptions if eligible else [],
                limitations=reasons,
                subject_id=quotation.supplier_id,
            )
        )

    eligible_evaluations = [evaluation for evaluation in evaluations if evaluation.eligible]
    eligible_evaluations.sort(
        key=lambda evaluation: (evaluation.evaluated_total, evaluation.supplier_id)
    )
    ranking = [evaluation.supplier_id for evaluation in eligible_evaluations]
    lowest = ranking[0] if ranking else None

    if not ranking:
        evidence_pool = [
            evidence for evaluation in evaluations for evidence in evaluation.evidence_ids
        ]
        escalations.append(
            make_escalation(
                code=EscalationCode.NO_ELIGIBLE_SUPPLIER,
                subject=pack.pack_id,
                message=(
                    "No quotation is commercially complete enough to rank. Resolve the "
                    "blocking price, currency, unit, tax, or freight gaps first."
                ),
                severity=Severity.CRITICAL,
                missing_evidence=["at least one complete quotation"],
                evidence_ids=list(dict.fromkeys(evidence_pool))[:10],
            )
        )
    else:
        ranking_evidence = [
            evidence for evaluation in eligible_evaluations for evidence in evaluation.evidence_ids
        ]
        findings.append(
            make_finding(
                agent="bid_leveling",
                key="ranking",
                category="commercial_ranking",
                status=FindingStatus.PASS,
                statement=(
                    "Deterministic commercial ranking (lowest evaluated total first): "
                    + ", ".join(
                        f"{evaluation.supplier_id}={evaluation.evaluated_total}"
                        for evaluation in eligible_evaluations
                    )
                    + "."
                ),
                evidence_ids=list(dict.fromkeys(ranking_evidence)),
                confidence=build_confidence(
                    source_completeness=(supported_checks / max(total_checks, 1)),
                    extraction_quality=1.0,
                    rule_coverage=(len(eligible_evaluations) / max(len(evaluations), 1)),
                    cross_source_consistency=max(
                        0.0, 1.0 - 0.25 * (len(evaluations) - len(eligible_evaluations))
                    ),
                ),
                subject_id=lowest,
            )
        )

    payload = BidLevelingPayload(
        currency=pack.currency,
        evaluations=evaluations,
        ranking=ranking,
        lowest_evaluated_supplier_id=lowest,
        assumptions=assumptions,
    )
    status = (
        AgentStatus.ESCALATED
        if any(escalation.blocking for escalation in escalations)
        else AgentStatus.OK
    )
    return AgentOutcome(
        status=status,
        summary=(
            f"Evaluated {len(evaluations)} quotations; {len(ranking)} rankable; "
            f"lowest evaluated supplier: {lowest or 'none'}."
        ),
        payload=payload.model_dump(mode="json"),
        findings=findings,
        escalations=escalations,
        confidence=build_confidence(
            source_completeness=supported_checks / max(total_checks, 1),
            extraction_quality=1.0,
            rule_coverage=len(eligible_evaluations) / max(len(evaluations), 1),
            cross_source_consistency=max(
                0.0, 1.0 - 0.25 * (len(evaluations) - len(eligible_evaluations))
            ),
        ),
    )
