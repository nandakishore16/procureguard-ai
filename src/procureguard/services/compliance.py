"""Specification and submittal compliance service with deterministic rules."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from procureguard.schemas.agents import (
    CompliancePayload,
    ComplianceStatus,
    RequirementAssessment,
    SupplierCompliance,
)
from procureguard.schemas.common import AgentStatus, FindingStatus, Severity
from procureguard.schemas.findings import Contradiction, EscalationCode
from procureguard.schemas.procurement import (
    ProcurementPack,
    SupplierQuotation,
    TechnicalRequirement,
)
from procureguard.services.confidence import build_confidence, make_escalation, make_finding
from procureguard.services.evidence import (
    quote_line_evidence_id,
    requirement_evidence_id,
    submittal_item_evidence_id,
)
from procureguard.services.outcome import AgentOutcome

_NUMBER = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_NOTE = re.compile(r"([a-zA-Z_]+)=([^\s;]+)")
_MIN_CATEGORIES = ("rating", "efficiency", "warranty")
_MAX_CATEGORIES = ("transfer_time", "delivery_lead_time")
_NOTE_KEYS = {
    "ups_efficiency": "efficiency",
    "transformer_impedance": "impedance",
    "ats_transfer_time": "transfer_ms",
    "ups_rating": "rating_kva",
    "transformer_rating": "rating_kva",
}


def _number(value: str | None) -> Decimal | None:
    if value is None:
        return None
    match = _NUMBER.search(value)
    if match is None:
        return None
    try:
        return Decimal(match.group(0))
    except InvalidOperation:
        return None


def _compare(requirement: TechnicalRequirement, offered: str) -> tuple[ComplianceStatus, str]:
    expected_number = _number(requirement.expected_value)
    offered_number = _number(offered)
    category = requirement.category

    if expected_number is None or offered_number is None:
        expected_text = (requirement.expected_value or "").strip().casefold()
        offered_text = offered.strip().casefold()
        if expected_text and expected_text in offered_text:
            return ComplianceStatus.COMPLIANT, "Offered value contains the required standard."
        return (
            ComplianceStatus.NON_COMPLIANT,
            "Offered value does not contain the required standard/value.",
        )

    if any(token in category for token in _MIN_CATEGORIES):
        if offered_number >= expected_number:
            return ComplianceStatus.COMPLIANT, "Offered value meets or exceeds the minimum."
        return ComplianceStatus.NON_COMPLIANT, "Offered value is below the required minimum."

    if any(token in category for token in _MAX_CATEGORIES):
        if offered_number <= expected_number:
            return ComplianceStatus.COMPLIANT, "Offered value meets the maximum limit."
        return ComplianceStatus.NON_COMPLIANT, "Offered value exceeds the maximum limit."

    tolerance = _number(requirement.tolerance)
    if tolerance is not None:
        if abs(offered_number - expected_number) <= tolerance:
            return ComplianceStatus.COMPLIANT, "Offered value is within the stated tolerance."
        return ComplianceStatus.NON_COMPLIANT, "Offered value is outside the stated tolerance."

    if offered_number == expected_number:
        return ComplianceStatus.COMPLIANT, "Offered value matches the requirement."
    return ComplianceStatus.NON_COMPLIANT, "Offered value does not match the requirement."


def _contradiction_for_item(
    quotation: SupplierQuotation | None,
    submittal_id: str,
    requirement: TechnicalRequirement,
    offered_value: str,
) -> Contradiction | None:
    if quotation is None:
        return None
    note_key = _NOTE_KEYS.get(requirement.category)
    if note_key is None:
        return None
    offered_number = _number(offered_value)
    for line in quotation.line_items:
        for note in line.notes:
            for key, value in _NOTE.findall(note):
                if key != note_key:
                    continue
                note_number = _number(value)
                if offered_number is None or note_number is None:
                    if value.strip().casefold() != offered_value.strip().casefold():
                        continue
                    conflict = True
                else:
                    conflict = note_number != offered_number
                if not conflict:
                    continue
                subject = f"{quotation.supplier_id}:{requirement.requirement_id}"
                return Contradiction(
                    contradiction_id=f"c:{subject}",
                    subject=subject,
                    description=(
                        f"Submittal states {requirement.requirement_id}={offered_value}, "
                        f"but quotation {quotation.quotation_id} line {line.line_id} "
                        f"states {note_key}={value}."
                    ),
                    severity=Severity.HIGH,
                    evidence_ids=[
                        submittal_item_evidence_id(submittal_id, requirement.requirement_id),
                        quote_line_evidence_id(quotation.quotation_id, line.line_id),
                    ],
                )
    return None


def evaluate_compliance(pack: ProcurementPack) -> AgentOutcome:
    """Assess every supplier submittal against every technical requirement."""
    findings = []
    escalations = []
    contradictions: list[Contradiction] = []
    reports: list[SupplierCompliance] = []

    if not pack.technical_requirements:
        escalations.append(
            make_escalation(
                code=EscalationCode.MISSING_REQUIREMENT,
                subject=pack.pack_id,
                message="No technical requirements were supplied; compliance cannot be assessed.",
                severity=Severity.CRITICAL,
                missing_evidence=["technical requirements"],
                evidence_ids=[],
            )
        )
        payload = CompliancePayload(reports=[], requirement_count=0)
        return AgentOutcome(
            status=AgentStatus.ESCALATED,
            summary="No technical requirements supplied; no compliance assessment.",
            payload=payload.model_dump(mode="json"),
            escalations=escalations,
            confidence=build_confidence(
                source_completeness=0.0,
                extraction_quality=1.0,
                rule_coverage=0.0,
                cross_source_consistency=1.0,
            ),
        )

    if not pack.quotations:
        escalations.append(
            make_escalation(
                code=EscalationCode.MISSING_SUBMITTAL,
                subject=pack.pack_id,
                message="No supplier quotations were supplied; there is no supplier to assess.",
                severity=Severity.CRITICAL,
                missing_evidence=["supplier quotations and submittals"],
                evidence_ids=[],
            )
        )

    submittals_by_supplier = {submittal.supplier_id: submittal for submittal in pack.submittals}
    total_assessed = 0
    total_compliant = 0

    for quotation in pack.quotations:
        supplier_id = quotation.supplier_id
        submittal = submittals_by_supplier.get(supplier_id)
        assessments: list[RequirementAssessment] = []
        mandatory_violations: list[str] = []
        report_evidence: list[str] = []
        supplier_contradictions: list[Contradiction] = []

        if submittal is None:
            escalations.append(
                make_escalation(
                    code=EscalationCode.MISSING_SUBMITTAL,
                    subject=supplier_id,
                    message=(
                        f"No submittal package was supplied for {supplier_id}; compliance is "
                        "unverifiable and no requirement is marked compliant."
                    ),
                    severity=Severity.CRITICAL,
                    missing_evidence=[f"submittal for {supplier_id}"],
                    evidence_ids=[
                        requirement_evidence_id(requirement.requirement_id)
                        for requirement in pack.technical_requirements
                    ],
                )
            )

        items_by_requirement: dict[str, list] = {}
        if submittal is not None:
            for item in submittal.items:
                items_by_requirement.setdefault(item.requirement_id, []).append(item)

        for requirement in pack.technical_requirements:
            requirement_evidence = requirement_evidence_id(requirement.requirement_id)
            report_evidence.append(requirement_evidence)
            items = items_by_requirement.get(requirement.requirement_id, [])
            if not items:
                status = ComplianceStatus.MISSING
                offered_value = None
                rationale = "No submittal item responds to this requirement."
                assessment_evidence = [requirement_evidence]
                escalations.append(
                    make_escalation(
                        code=EscalationCode.MISSING_REQUIREMENT,
                        subject=f"{supplier_id}:{requirement.requirement_id}",
                        message=(
                            f"{supplier_id} did not submit a response for "
                            f"{requirement.requirement_id}. It is unverifiable, not compliant."
                        ),
                        severity=Severity.HIGH if requirement.mandatory else Severity.MEDIUM,
                        missing_evidence=[
                            f"submittal response for {supplier_id}/{requirement.requirement_id}"
                        ],
                        blocking=requirement.mandatory,
                        evidence_ids=[requirement_evidence],
                    )
                )
            else:
                distinct_values = {(item.offered_value or "").strip().casefold() for item in items}
                item = items[0]
                offered_value = item.offered_value
                assessment_evidence = [
                    submittal_item_evidence_id(submittal.submittal_id, requirement.requirement_id)
                ]
                if len(distinct_values) > 1:
                    status = ComplianceStatus.UNCERTAIN
                    rationale = "Multiple conflicting submittal values were supplied."
                    contradiction = Contradiction(
                        contradiction_id=(
                            f"c:{supplier_id}:{requirement.requirement_id}:duplicate"
                        ),
                        subject=f"{supplier_id}:{requirement.requirement_id}",
                        description=(
                            f"{supplier_id} submitted conflicting values for "
                            f"{requirement.requirement_id}."
                        ),
                        severity=Severity.HIGH,
                        evidence_ids=assessment_evidence,
                    )
                    supplier_contradictions.append(contradiction)
                    contradictions.append(contradiction)
                    escalations.append(
                        make_escalation(
                            code=EscalationCode.CONTRADICTORY_DOCUMENTS,
                            subject=f"{supplier_id}:{requirement.requirement_id}",
                            message=(
                                f"Conflicting submittal values exist for "
                                f"{supplier_id}/{requirement.requirement_id}; resolve the "
                                "contradiction before compliance can be determined."
                            ),
                            severity=Severity.HIGH,
                            missing_evidence=["single authoritative submittal value"],
                            evidence_ids=assessment_evidence,
                        )
                    )
                elif not item.documentation_attached:
                    status = ComplianceStatus.UNCERTAIN
                    rationale = "Submittal states a value but attaches no supporting document."
                    escalations.append(
                        make_escalation(
                            code=EscalationCode.UNVERIFIABLE_REQUIREMENT,
                            subject=f"{supplier_id}:{requirement.requirement_id}",
                            message=(
                                f"{supplier_id} states {requirement.requirement_id} but provides "
                                "no supporting documentation."
                            ),
                            severity=Severity.HIGH,
                            missing_evidence=[
                                f"supporting documentation for {requirement.requirement_id}"
                            ],
                            blocking=requirement.mandatory,
                            evidence_ids=assessment_evidence,
                        )
                    )
                elif (
                    item.unit
                    and requirement.unit
                    and item.unit.casefold() != requirement.unit.casefold()
                ):
                    status = ComplianceStatus.UNCERTAIN
                    rationale = (
                        f"Offered unit {item.unit!r} does not match required unit "
                        f"{requirement.unit!r}."
                    )
                    escalations.append(
                        make_escalation(
                            code=EscalationCode.INCOMPATIBLE_UNITS,
                            subject=f"{supplier_id}:{requirement.requirement_id}",
                            message=(
                                f"Unit mismatch for {requirement.requirement_id}: offered "
                                f"{item.unit!r}, required {requirement.unit!r}."
                            ),
                            severity=Severity.HIGH,
                            missing_evidence=["normalized unit"],
                            blocking=requirement.mandatory,
                            evidence_ids=assessment_evidence,
                        )
                    )
                elif offered_value is None:
                    status = ComplianceStatus.MISSING
                    rationale = "Submittal item does not state an offered value."
                else:
                    status, rationale = _compare(requirement, offered_value)
                    contradiction = _contradiction_for_item(
                        quotation, submittal.submittal_id, requirement, offered_value
                    )
                    if contradiction is not None:
                        supplier_contradictions.append(contradiction)
                        contradictions.append(contradiction)
                        status = ComplianceStatus.UNCERTAIN
                        rationale += " A contradictory value appears in the quotation."
                        escalations.append(
                            make_escalation(
                                code=EscalationCode.CONTRADICTORY_DOCUMENTS,
                                subject=f"{supplier_id}:{requirement.requirement_id}",
                                message=(
                                    f"{supplier_id} has conflicting values for "
                                    f"{requirement.requirement_id} between submittal and "
                                    "quotation."
                                ),
                                severity=Severity.HIGH,
                                missing_evidence=["single authoritative technical value"],
                                evidence_ids=contradiction.evidence_ids,
                            )
                        )

            if status == ComplianceStatus.NON_COMPLIANT and requirement.mandatory:
                mandatory_violations.append(requirement.requirement_id)
                escalations.append(
                    make_escalation(
                        code=EscalationCode.MANDATORY_REQUIREMENT_VIOLATION,
                        subject=f"{supplier_id}:{requirement.requirement_id}",
                        message=(
                            f"{supplier_id} is non-compliant with mandatory requirement "
                            f"{requirement.requirement_id}."
                        ),
                        severity=Severity.CRITICAL,
                        missing_evidence=[f"compliant solution for {requirement.requirement_id}"],
                        evidence_ids=assessment_evidence,
                    )
                )

            assessments.append(
                RequirementAssessment(
                    requirement_id=requirement.requirement_id,
                    statement=requirement.statement,
                    category=requirement.category,
                    mandatory=requirement.mandatory,
                    status=status,
                    expected_value=requirement.expected_value,
                    offered_value=offered_value,
                    rationale=rationale,
                    evidence_ids=list(dict.fromkeys(assessment_evidence)),
                )
            )

        compliant_count = sum(
            1 for assessment in assessments if assessment.status == ComplianceStatus.COMPLIANT
        )
        non_compliant_count = sum(
            1 for assessment in assessments if assessment.status == ComplianceStatus.NON_COMPLIANT
        )
        missing_count = sum(
            1 for assessment in assessments if assessment.status == ComplianceStatus.MISSING
        )
        uncertain_count = sum(
            1 for assessment in assessments if assessment.status == ComplianceStatus.UNCERTAIN
        )
        total_assessed += len(assessments)
        total_compliant += compliant_count

        report = SupplierCompliance(
            supplier_id=supplier_id,
            quotation_id=quotation.quotation_id,
            assessments=assessments,
            compliant_count=compliant_count,
            non_compliant_count=non_compliant_count,
            missing_count=missing_count,
            uncertain_count=uncertain_count,
            mandatory_violations=mandatory_violations,
            evidence_ids=list(dict.fromkeys(report_evidence)),
        )
        reports.append(report)

        report_confidence = build_confidence(
            source_completeness=(
                sum(
                    1 for assessment in assessments if assessment.status != ComplianceStatus.MISSING
                )
                / max(len(assessments), 1)
            ),
            extraction_quality=1.0,
            rule_coverage=(
                sum(
                    1
                    for assessment in assessments
                    if assessment.status
                    in (ComplianceStatus.COMPLIANT, ComplianceStatus.NON_COMPLIANT)
                )
                / max(len(assessments), 1)
            ),
            cross_source_consistency=max(0.0, 1.0 - 0.25 * len(supplier_contradictions)),
        )
        status = (
            FindingStatus.PASS
            if not mandatory_violations and missing_count == 0
            else FindingStatus.FAIL
        )
        findings.append(
            make_finding(
                agent="compliance",
                key=f"{supplier_id}:summary",
                category="submittal_compliance",
                status=status,
                statement=(
                    f"{supplier_id}: {compliant_count} compliant, "
                    f"{non_compliant_count} non-compliant, {missing_count} missing, "
                    f"{uncertain_count} uncertain; mandatory violations: "
                    f"{', '.join(mandatory_violations) or 'none'}."
                ),
                evidence_ids=report.evidence_ids
                or [requirement_evidence_id(pack.technical_requirements[0].requirement_id)],
                confidence=report_confidence,
                limitations=(
                    ["Mandatory non-compliance blocks recommendation."]
                    if mandatory_violations
                    else []
                ),
                subject_id=supplier_id,
            )
        )

    status = (
        AgentStatus.ESCALATED
        if any(escalation.blocking for escalation in escalations)
        else (AgentStatus.INSUFFICIENT_EVIDENCE if escalations else AgentStatus.OK)
    )
    payload = CompliancePayload(reports=reports, requirement_count=len(pack.technical_requirements))
    confidence = build_confidence(
        source_completeness=total_assessed
        / max(len(pack.quotations) * len(pack.technical_requirements), 1),
        extraction_quality=1.0,
        rule_coverage=total_compliant / max(total_assessed, 1),
        cross_source_consistency=max(0.0, 1.0 - 0.25 * len(contradictions)),
    )
    return AgentOutcome(
        status=status,
        summary=(
            f"Assessed {total_assessed} requirement responses across {len(reports)} suppliers; "
            f"{sum(len(report.mandatory_violations) for report in reports)} mandatory violations."
        ),
        payload=payload.model_dump(mode="json"),
        findings=findings,
        escalations=escalations,
        contradictions=contradictions,
        confidence=confidence,
    )
