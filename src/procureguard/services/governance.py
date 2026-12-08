"""Procurement Governance and Reviewer service. Fail closed, never approve."""

from __future__ import annotations

from pydantic import ValidationError

from procureguard.core.errors import EvidenceValidationError
from procureguard.schemas.agents import (
    BidEvaluation,
    BidLevelingPayload,
    CompliancePayload,
    ComplianceStatus,
    DeliveryAssessment,
    GovernancePayload,
    RecommendationStatus,
    ScheduleRiskPayload,
    SupplierCompliance,
)
from procureguard.schemas.common import AgentName, AgentStatus, FindingStatus, Severity
from procureguard.schemas.envelope import AgentResult
from procureguard.schemas.findings import Contradiction, Escalation, EscalationCode
from procureguard.schemas.procurement import ProcurementPack
from procureguard.services.confidence import build_confidence, make_escalation, make_finding
from procureguard.services.evidence import EvidenceLedger
from procureguard.services.outcome import AgentOutcome

_REQUIRED_SPECIALISTS = (AgentName.BID_LEVELING, AgentName.COMPLIANCE, AgentName.SCHEDULE_RISK)


def _result_map(results: list[AgentResult]) -> dict[AgentName, AgentResult]:
    return {result.agent_name: result for result in results}


def _payload_of(result: AgentResult | None, model: type) -> object | None:
    if result is None:
        return None
    try:
        return model.model_validate(result.payload)
    except ValidationError:
        return None


def _subject_matches_key(subject: str | None, key: str) -> bool:
    """Return whether ``subject`` is ``key`` or is scoped under ``key``.

    The ``:`` delimiter check prevents ``SUP-1`` from matching ``SUP-10``.
    """
    if subject is None:
        return False
    return subject == key or subject.startswith(f"{key}:")


def _subject_owner(
    subject: str | None,
    supplier_ids: set[str],
    quotation_owners: dict[str, str],
) -> str | None:
    """Return the supplier that owns an escalation subject, if any.

    ``None`` means the escalation is assessment-wide (e.g. a missing specialist
    payload or pack-level policy violation) rather than attributable to one bidder.
    """
    if subject is None:
        return None
    for quotation_id, supplier_id in quotation_owners.items():
        if _subject_matches_key(subject, quotation_id):
            return supplier_id
    for supplier_id in supplier_ids:
        if _subject_matches_key(subject, supplier_id):
            return supplier_id
    return None


def _supplier_escalations(
    escalations: list[Escalation], supplier_id: str, quotation_id: str | None = None
) -> list[Escalation]:
    """Return blocking escalations attributable to one supplier or its quotation."""
    keys = [supplier_id] + ([quotation_id] if quotation_id else [])
    return [
        escalation
        for escalation in escalations
        if escalation.blocking
        and any(_subject_matches_key(escalation.subject_id, key) for key in keys)
    ]


def _mandatory_failures(report: SupplierCompliance) -> list[str]:
    failures: list[str] = []
    for assessment in report.assessments:
        if assessment.mandatory and assessment.status != ComplianceStatus.COMPLIANT:
            failures.append(assessment.requirement_id)
    return failures


def review_governance(
    pack: ProcurementPack,
    specialist_results: list[AgentResult],
    *,
    evidence_min_confidence: float = 0.60,
) -> AgentOutcome:
    """Validate specialist outputs and produce a human-review recommendation."""
    findings = []
    escalations: list[Escalation] = []
    contradictions: list[Contradiction] = []
    ledger = EvidenceLedger(pack.evidence)
    results = _result_map(specialist_results)
    specialist_statuses = {result.agent_name.value: result.status for result in specialist_results}

    for specialist in _REQUIRED_SPECIALISTS:
        if specialist not in results:
            escalations.append(
                make_escalation(
                    code=EscalationCode.MISSING_SPECIALIST_OUTPUT,
                    subject=specialist.value,
                    message=(
                        f"Required specialist output {specialist.value!r} is missing; "
                        "governance cannot make a recommendation."
                    ),
                    severity=Severity.CRITICAL,
                    missing_evidence=[f"{specialist.value} result"],
                    evidence_ids=[],
                )
            )

    for result in specialist_results:
        try:
            ledger.validate_result(result)
        except EvidenceValidationError as exc:
            escalations.append(
                make_escalation(
                    code=EscalationCode.INVALID_EVIDENCE,
                    subject=result.agent_name.value,
                    message=(
                        f"Specialist {result.agent_name.value!r} returned evidence that is not "
                        "present in the supplied pack."
                    ),
                    severity=Severity.CRITICAL,
                    missing_evidence=sorted(exc.details.get("missing_evidence_ids", [])),
                    evidence_ids=[],
                )
            )
        contradictions.extend(result.contradictions)
        escalations.extend(result.escalations)

    if pack.purchase_orders and any(not order.read_only for order in pack.purchase_orders):
        escalations.append(
            make_escalation(
                code=EscalationCode.READ_ONLY_VIOLATION,
                subject=pack.pack_id,
                message=(
                    "A purchase-order record is not marked read-only. ProcureGuard never "
                    "executes or approves procurement transactions."
                ),
                severity=Severity.CRITICAL,
                missing_evidence=["read-only purchase-order records"],
                evidence_ids=[],
            )
        )
    if bool(pack.metadata.get("execute_transaction")):
        escalations.append(
            make_escalation(
                code=EscalationCode.READ_ONLY_VIOLATION,
                subject=pack.pack_id,
                message="Transaction execution is outside ProcureGuard's read-only scope.",
                severity=Severity.CRITICAL,
                missing_evidence=[],
                evidence_ids=[],
            )
        )

    bid_payload = _payload_of(results.get(AgentName.BID_LEVELING), BidLevelingPayload)
    compliance_payload = _payload_of(results.get(AgentName.COMPLIANCE), CompliancePayload)
    schedule_payload = _payload_of(results.get(AgentName.SCHEDULE_RISK), ScheduleRiskPayload)

    mandatory_violations: list[str] = []
    if isinstance(compliance_payload, CompliancePayload):
        for report in compliance_payload.reports:
            for requirement_id in _mandatory_failures(report):
                mandatory_violations.append(f"{report.supplier_id}:{requirement_id}")
    else:
        escalations.append(
            make_escalation(
                code=EscalationCode.MISSING_SPECIALIST_OUTPUT,
                subject="compliance_payload",
                message="Compliance payload is missing or invalid; approval is blocked.",
                severity=Severity.CRITICAL,
                missing_evidence=["valid compliance payload"],
                evidence_ids=[],
            )
        )

    bid_evaluations: list[BidEvaluation] = []
    if isinstance(bid_payload, BidLevelingPayload):
        bid_evaluations = bid_payload.evaluations
    else:
        escalations.append(
            make_escalation(
                code=EscalationCode.MISSING_SPECIALIST_OUTPUT,
                subject="bid_leveling_payload",
                message="Bid leveling payload is missing or invalid; approval is blocked.",
                severity=Severity.CRITICAL,
                missing_evidence=["valid bid leveling payload"],
                evidence_ids=[],
            )
        )

    compliance_reports: dict[str, SupplierCompliance] = {}
    if isinstance(compliance_payload, CompliancePayload):
        compliance_reports = {report.supplier_id: report for report in compliance_payload.reports}
    deliveries: dict[str, DeliveryAssessment] = {}
    if isinstance(schedule_payload, ScheduleRiskPayload):
        deliveries = {delivery.supplier_id: delivery for delivery in schedule_payload.deliveries}

    supplier_ids = (
        {evaluation.supplier_id for evaluation in bid_evaluations}
        | set(compliance_reports)
        | set(deliveries)
    )
    quotation_owners = {
        quotation.quotation_id: quotation.supplier_id for quotation in pack.quotations
    }
    for evaluation in bid_evaluations:
        quotation_owners.setdefault(evaluation.quotation_id, evaluation.supplier_id)
    for report in compliance_reports.values():
        quotation_owners.setdefault(report.quotation_id, report.supplier_id)
    for delivery in deliveries.values():
        quotation_owners.setdefault(delivery.quotation_id, delivery.supplier_id)

    eligible = [evaluation for evaluation in bid_evaluations if evaluation.eligible]
    candidates: list[BidEvaluation] = []
    on_time_exists = any(
        not delivery.late for delivery in deliveries.values() if delivery.promised_date is not None
    )
    for evaluation in eligible:
        report = compliance_reports.get(evaluation.supplier_id)
        delivery = deliveries.get(evaluation.supplier_id)
        if report is None or delivery is None:
            continue
        if _mandatory_failures(report):
            continue
        if delivery.late and on_time_exists:
            continue
        if _supplier_escalations(
            escalations, evaluation.supplier_id, evaluation.quotation_id
        ):
            continue
        candidates.append(evaluation)

    candidates.sort(key=lambda evaluation: (evaluation.evaluated_total, evaluation.supplier_id))

    if bid_payload is not None and isinstance(bid_payload, BidLevelingPayload):
        for evaluation in eligible:
            report = compliance_reports.get(evaluation.supplier_id)
            if report is None:
                continue
            failures = _mandatory_failures(report)
            if failures:
                evidence = list(
                    dict.fromkeys(
                        [
                            *evaluation.evidence_ids[:3],
                            *[
                                evidence_id
                                for assessment in report.assessments
                                for evidence_id in assessment.evidence_ids
                            ][:3],
                        ]
                    )
                )
                if evidence:
                    contradictions.append(
                        Contradiction(
                            contradiction_id=f"c:commercial-vs-compliance:{evaluation.supplier_id}",
                            subject=evaluation.supplier_id,
                            description=(
                                f"{evaluation.supplier_id} is commercially rankable but is not "
                                f"compliant with mandatory requirements: {', '.join(failures)}."
                            ),
                            severity=Severity.HIGH,
                            evidence_ids=evidence,
                        )
                    )

    for contradiction in contradictions:
        escalations.append(
            make_escalation(
                code=EscalationCode.CONTRADICTORY_DOCUMENTS,
                subject=contradiction.subject,
                message=contradiction.description,
                severity=contradiction.severity,
                missing_evidence=["resolution of contradictory evidence"],
                evidence_ids=contradiction.evidence_ids,
            )
        )

    confidence_scores = [
        result.confidence.score for result in specialist_results if result.confidence is not None
    ]
    if confidence_scores and min(confidence_scores) < evidence_min_confidence:
        escalations.append(
            make_escalation(
                code=EscalationCode.LOW_CONFIDENCE,
                subject=pack.pack_id,
                message=(
                    "At least one specialist confidence score is below the configured "
                    f"threshold {evidence_min_confidence:.2f}; human review is required."
                ),
                severity=Severity.HIGH,
                missing_evidence=["stronger evidence coverage"],
                evidence_ids=[],
            )
        )

    blocking = [escalation for escalation in escalations if escalation.blocking]
    assessment_wide_blocking = [
        escalation
        for escalation in blocking
        if _subject_owner(escalation.subject_id, supplier_ids, quotation_owners) is None
    ]
    recommendation: RecommendationStatus
    recommended_supplier: str | None = None
    rationale: str
    evidence_ids: list[str] = []

    if candidates and not assessment_wide_blocking:
        chosen = candidates[0]
        report = compliance_reports[chosen.supplier_id]
        delivery = deliveries[chosen.supplier_id]
        recommended_supplier = chosen.supplier_id
        recommendation = RecommendationStatus.RECOMMEND_FOR_REVIEW
        evidence_ids = list(
            dict.fromkeys(
                [
                    *chosen.evidence_ids,
                    *[
                        evidence_id
                        for assessment in report.assessments
                        for evidence_id in assessment.evidence_ids
                    ],
                    *delivery.evidence_ids,
                ]
            )
        )
        rationale = (
            f"Recommend {chosen.supplier_name} for human review: evaluated total "
            f"{chosen.evaluated_total} {chosen.currency}, all supplied mandatory "
            f"requirements compliant, and committed delivery {delivery.promised_date} "
            f"against required {delivery.required_date}. This is decision support only; "
            "no purchase order or vendor communication is authorized."
        )
    elif candidates:
        chosen = candidates[0]
        recommendation = RecommendationStatus.NO_RECOMMENDATION
        report = compliance_reports[chosen.supplier_id]
        evidence_ids = list(
            dict.fromkeys(
                [
                    *chosen.evidence_ids,
                    *[
                        evidence_id
                        for assessment in report.assessments
                        for evidence_id in assessment.evidence_ids
                    ],
                ]
            )
        )
        rationale = (
            f"{chosen.supplier_name} is the strongest commercial candidate, but unresolved "
            "critical evidence gaps block a recommendation. Resolve the listed escalations."
        )
    elif eligible:
        recommendation = RecommendationStatus.NO_RECOMMENDATION
        rationale = (
            "Commercially rankable bids exist, but mandatory compliance or schedule evidence "
            "prevents a recommendation."
        )
    else:
        recommendation = RecommendationStatus.ESCALATE
        rationale = (
            "No commercially rankable bid is supported by compliant, on-time evidence. "
            "A human reviewer must resolve the missing or contradictory information."
        )
        escalations.append(
            make_escalation(
                code=EscalationCode.NO_ELIGIBLE_SUPPLIER,
                subject=pack.pack_id,
                message="No supplier satisfies the current commercial and compliance evidence.",
                severity=Severity.CRITICAL,
                missing_evidence=["a compliant, completely priced, on-time bid"],
                evidence_ids=[],
            )
        )

    if not evidence_ids:
        for evaluation in bid_evaluations:
            evidence_ids.extend(evaluation.evidence_ids[:1])
        evidence_ids = list(dict.fromkeys(evidence_ids))[:5]
    if recommendation == RecommendationStatus.RECOMMEND_FOR_REVIEW and recommended_supplier:
        findings.append(
            make_finding(
                agent="governance",
                key=f"recommendation:{recommended_supplier}",
                category="governance_recommendation",
                status=FindingStatus.PASS,
                statement=rationale,
                evidence_ids=evidence_ids,
                confidence=build_confidence(
                    source_completeness=len(results) / len(_REQUIRED_SPECIALISTS),
                    extraction_quality=(
                        sum(confidence_scores) / len(confidence_scores)
                        if confidence_scores
                        else 0.0
                    ),
                    rule_coverage=1.0,
                    cross_source_consistency=max(0.0, 1.0 - 0.25 * len(contradictions)),
                ),
                assumptions=["Human reviewer makes the final procurement decision."],
                limitations=["No purchase order, vendor contact, or bid submission is performed."],
                subject_id=recommended_supplier,
            )
        )
    elif evidence_ids:
        findings.append(
            make_finding(
                agent="governance",
                key="no-recommendation",
                category="governance_recommendation",
                status=FindingStatus.FAIL,
                statement=rationale,
                evidence_ids=evidence_ids,
                confidence=build_confidence(
                    source_completeness=len(results) / len(_REQUIRED_SPECIALISTS),
                    extraction_quality=(
                        sum(confidence_scores) / len(confidence_scores)
                        if confidence_scores
                        else 0.0
                    ),
                    rule_coverage=0.0,
                    cross_source_consistency=max(0.0, 1.0 - 0.25 * len(contradictions)),
                ),
                limitations=["Human review is required."],
                subject_id=recommended_supplier,
            )
        )

    blocking = [escalation for escalation in escalations if escalation.blocking]
    payload = GovernancePayload(
        recommendation=recommendation,
        recommended_supplier_id=recommended_supplier,
        rationale=rationale,
        specialist_statuses=specialist_statuses,
        contradictions=contradictions,
        blocking_escalations=blocking,
        mandatory_violations=mandatory_violations,
        human_review_required=True,
        evidence_ids=evidence_ids,
    )
    if recommendation == RecommendationStatus.ESCALATE or blocking:
        status = AgentStatus.ESCALATED
    elif recommendation == RecommendationStatus.NO_RECOMMENDATION:
        status = AgentStatus.INSUFFICIENT_EVIDENCE
    else:
        status = AgentStatus.OK

    if recommendation == RecommendationStatus.RECOMMEND_FOR_REVIEW:
        rule_coverage = 1.0
    elif candidates:
        rule_coverage = 0.5
    else:
        rule_coverage = 0.0
    confidence = build_confidence(
        source_completeness=len(results) / len(_REQUIRED_SPECIALISTS),
        extraction_quality=(
            sum(confidence_scores) / len(confidence_scores) if confidence_scores else 0.0
        ),
        rule_coverage=rule_coverage,
        cross_source_consistency=max(
            0.0,
            1.0 - min(1.0, 0.15 * len(blocking)) - 0.25 * len(contradictions),
        ),
    )
    return AgentOutcome(
        status=status,
        summary=(
            f"Governance recommendation: {recommendation.value}"
            + (f" ({recommended_supplier})" if recommended_supplier else "")
            + f"; {len(blocking)} blocking escalations."
        ),
        payload=payload.model_dump(mode="json"),
        findings=findings,
        escalations=escalations,
        contradictions=contradictions,
        confidence=confidence,
    )
