"""Specification and submittal compliance tests."""

from __future__ import annotations

from procureguard.agents.compliance import run as run_compliance
from procureguard.schemas.common import AgentName, AgentStatus
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import SubmittalItem
from procureguard.services.compliance import evaluate_compliance
from procureguard.services.evidence import EvidenceLedger
from tests.helpers import line, make_pack, make_request, quotation, submittal


def _all_compliant_items() -> list[SubmittalItem]:
    return [
        SubmittalItem(
            requirement_id="R-RATING", offered_value="500", unit="kVA", documentation_attached=True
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
    ]


def test_all_compliant_submittal_passes_mandatory_requirements() -> None:
    pack = make_pack(submittals=[submittal("SUP-A", items=_all_compliant_items())])
    outcome = evaluate_compliance(pack)
    report = outcome.payload["reports"][0]
    assert report["compliant_count"] == 4
    assert report["mandatory_violations"] == []
    assert outcome.status == AgentStatus.OK


def test_minimum_and_maximum_rules_are_enforced() -> None:
    items = _all_compliant_items()
    items[0].offered_value = "450"  # below 500 kVA minimum
    items[2].offered_value = "120"  # above 100 ms maximum
    pack = make_pack(submittals=[submittal("SUP-A", items=items)])
    outcome = evaluate_compliance(pack)
    report = outcome.payload["reports"][0]
    statuses = {item["requirement_id"]: item["status"] for item in report["assessments"]}
    assert statuses["R-RATING"] == "non_compliant"
    assert statuses["R-TRANSFER"] == "non_compliant"
    assert report["mandatory_violations"] == ["R-RATING", "R-TRANSFER"]
    assert any(
        escalation.code == EscalationCode.MANDATORY_REQUIREMENT_VIOLATION
        for escalation in outcome.escalations
    )


def test_tolerance_rule_accepts_within_range_and_rejects_outside() -> None:
    inside = _all_compliant_items()
    inside[3].offered_value = "5.99"
    outside = _all_compliant_items()
    outside[3].offered_value = "6.10"
    inside_outcome = evaluate_compliance(make_pack(submittals=[submittal("SUP-A", items=inside)]))
    outside_outcome = evaluate_compliance(make_pack(submittals=[submittal("SUP-A", items=outside)]))
    inside_status = {
        item["requirement_id"]: item["status"]
        for item in inside_outcome.payload["reports"][0]["assessments"]
    }
    outside_status = {
        item["requirement_id"]: item["status"]
        for item in outside_outcome.payload["reports"][0]["assessments"]
    }
    assert inside_status["R-IMP"] == "compliant"
    assert outside_status["R-IMP"] == "non_compliant"


def test_missing_requirement_response_is_unverifiable_and_blocking() -> None:
    items = [item for item in _all_compliant_items() if item.requirement_id != "R-TRANSFER"]
    pack = make_pack(submittals=[submittal("SUP-A", items=items)])
    outcome = evaluate_compliance(pack)
    report = outcome.payload["reports"][0]
    statuses = {item["requirement_id"]: item["status"] for item in report["assessments"]}
    assert statuses["R-TRANSFER"] == "missing"
    assert report["missing_count"] == 1
    assert any(
        escalation.code == EscalationCode.MISSING_REQUIREMENT and escalation.blocking
        for escalation in outcome.escalations
    )


def test_non_mandatory_missing_response_does_not_block() -> None:
    items = [item for item in _all_compliant_items() if item.requirement_id != "R-IMP"]
    pack = make_pack(submittals=[submittal("SUP-A", items=items)])
    outcome = evaluate_compliance(pack)
    missing_escalations = [
        escalation
        for escalation in outcome.escalations
        if escalation.code == EscalationCode.MISSING_REQUIREMENT
    ]
    assert missing_escalations
    assert all(not escalation.blocking for escalation in missing_escalations)


def test_missing_submittal_is_escalated_and_not_marked_compliant() -> None:
    pack = make_pack(quotations=[quotation("SUP-A")], submittals=[])
    outcome = evaluate_compliance(pack)
    report = outcome.payload["reports"][0]
    assert report["compliant_count"] == 0
    assert all(item["status"] == "missing" for item in report["assessments"])
    assert any(
        escalation.code == EscalationCode.MISSING_SUBMITTAL for escalation in outcome.escalations
    )
    assert outcome.status == AgentStatus.ESCALATED


def test_undocumented_submittal_is_uncertain() -> None:
    items = _all_compliant_items()
    items[1].documentation_attached = False
    pack = make_pack(submittals=[submittal("SUP-A", items=items)])
    outcome = evaluate_compliance(pack)
    statuses = {
        item["requirement_id"]: item["status"]
        for item in outcome.payload["reports"][0]["assessments"]
    }
    assert statuses["R-EFF"] == "uncertain"
    assert any(
        escalation.code == EscalationCode.UNVERIFIABLE_REQUIREMENT
        for escalation in outcome.escalations
    )


def test_unit_mismatch_is_uncertain_not_compliant() -> None:
    items = _all_compliant_items()
    items[1].unit = "%"
    pack = make_pack(submittals=[submittal("SUP-A", items=items)])
    outcome = evaluate_compliance(pack)
    statuses = {
        item["requirement_id"]: item["status"]
        for item in outcome.payload["reports"][0]["assessments"]
    }
    assert statuses["R-EFF"] == "uncertain"
    assert any(
        escalation.code == EscalationCode.INCOMPATIBLE_UNITS for escalation in outcome.escalations
    )


def test_conflicting_duplicate_submittal_values_are_contradictory() -> None:
    items = _all_compliant_items()
    items.append(
        SubmittalItem(
            requirement_id="R-EFF",
            offered_value="94.0",
            unit="percent",
            documentation_attached=True,
        )
    )
    pack = make_pack(submittals=[submittal("SUP-A", items=items)])
    outcome = evaluate_compliance(pack)
    statuses = {
        item["requirement_id"]: item["status"]
        for item in outcome.payload["reports"][0]["assessments"]
    }
    assert statuses["R-EFF"] == "uncertain"
    assert any(
        contradiction.contradiction_id.endswith(":duplicate")
        for contradiction in outcome.contradictions
    )


def test_quotation_note_conflict_with_submittal_is_contradiction() -> None:
    pack = make_pack(
        quotations=[
            quotation(
                "SUP-A",
                lines=[line(unit_price="100.00", notes=["impedance=6.50"])],
            )
        ],
        submittals=[submittal("SUP-A", items=_all_compliant_items())],
    )
    outcome = evaluate_compliance(pack)
    statuses = {
        item["requirement_id"]: item["status"]
        for item in outcome.payload["reports"][0]["assessments"]
    }
    assert statuses["R-IMP"] == "uncertain"
    assert any(
        contradiction.subject.startswith("SUP-A") for contradiction in outcome.contradictions
    )


def test_no_technical_requirements_escalates() -> None:
    pack = make_pack(technical_requirements=[])
    outcome = evaluate_compliance(pack)
    assert outcome.status == AgentStatus.ESCALATED
    assert any(
        escalation.code == EscalationCode.MISSING_REQUIREMENT for escalation in outcome.escalations
    )


def test_synthetic_pack_compliance_outcomes() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    outcome = evaluate_compliance(pack)
    reports = {report["supplier_id"]: report for report in outcome.payload["reports"]}
    assert "RQ-05" in reports["SUP-ATLAS"]["mandatory_violations"]
    assert "RQ-02" in reports["SUP-BEACON"]["mandatory_violations"]
    assert "RQ-04" in reports["SUP-BEACON"]["mandatory_violations"]
    assert reports["SUP-COBALT"]["mandatory_violations"] == []
    assert any(
        contradiction.subject.startswith("SUP-ATLAS") for contradiction in outcome.contradictions
    )


def test_compliance_agent_result_evidence_is_valid() -> None:
    pack = make_pack(submittals=[submittal("SUP-A", items=_all_compliant_items())])
    result = run_compliance(make_request(pack, AgentName.COMPLIANCE))
    EvidenceLedger(pack.evidence).validate_result(result)
    assert result.payload["requirement_count"] == 4
