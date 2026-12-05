"""Governance reviewer tests: fail closed, evidence validated, never autonomous."""

from __future__ import annotations

from procureguard.agents.bid_leveling import run as run_bid
from procureguard.agents.compliance import run as run_compliance
from procureguard.agents.document_intelligence import run as run_document
from procureguard.agents.governance import run as run_governance
from procureguard.agents.schedule_risk import run as run_schedule
from procureguard.schemas.common import AgentName, AgentStatus
from procureguard.schemas.findings import EscalationCode
from procureguard.services.evidence import EvidenceLedger
from tests.helpers import make_pack, make_request, purchase_order


def _specialist_results(pack):
    return [
        run_document(make_request(pack, AgentName.DOCUMENT_INTELLIGENCE)),
        run_bid(make_request(pack, AgentName.BID_LEVELING)),
        run_compliance(make_request(pack, AgentName.COMPLIANCE)),
        run_schedule(make_request(pack, AgentName.SCHEDULE_RISK)),
    ]


def test_governance_recommends_compliant_on_time_supplier_for_human_review() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    results = _specialist_results(pack)
    request = make_request(
        pack,
        AgentName.GOVERNANCE,
        specialist_results=results,
    )
    result = run_governance(request)
    payload = result.payload
    assert payload["recommendation"] == "recommend_for_review"
    assert payload["recommended_supplier_id"] == "SUP-COBALT"
    assert payload["human_review_required"] is True
    assert "decision support" in payload["rationale"].casefold()
    assert "no purchase order" in payload["rationale"].casefold()
    EvidenceLedger(pack.evidence).validate_result(result)


def test_governance_never_recommends_non_compliant_cheapest_bid() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    results = _specialist_results(pack)
    bid_payload = results[1].payload
    assert bid_payload["ranking"][0] == "SUP-ATLAS"
    result = run_governance(make_request(pack, AgentName.GOVERNANCE, specialist_results=results))
    assert result.payload["recommended_supplier_id"] != "SUP-ATLAS"
    assert any(
        contradiction.subject.startswith("SUP-ATLAS") for contradiction in result.contradictions
    )


def test_missing_specialist_output_blocks_recommendation() -> None:
    pack = make_pack()
    bid = run_bid(make_request(pack, AgentName.BID_LEVELING))
    result = run_governance(make_request(pack, AgentName.GOVERNANCE, specialist_results=[bid]))
    assert result.status == AgentStatus.ESCALATED
    assert any(
        escalation.code == EscalationCode.MISSING_SPECIALIST_OUTPUT
        for escalation in result.escalations
    )
    assert result.payload["recommendation"] in {"no_recommendation", "escalate"}


def test_invalid_specialist_evidence_is_escalated() -> None:
    pack = make_pack()
    results = _specialist_results(pack)
    tampered_finding = (
        results[1].findings[0].model_copy(update={"evidence_ids": ["ev:unknown:record"]})
    )
    tampered = results[1].model_copy(update={"findings": [tampered_finding]})
    results[1] = tampered
    result = run_governance(make_request(pack, AgentName.GOVERNANCE, specialist_results=results))
    assert any(
        escalation.code == EscalationCode.INVALID_EVIDENCE for escalation in result.escalations
    )
    assert result.status == AgentStatus.ESCALATED


def test_non_read_only_purchase_order_is_a_policy_violation() -> None:
    pack = make_pack(purchase_orders=[purchase_order(read_only=False)])
    results = _specialist_results(pack)
    result = run_governance(make_request(pack, AgentName.GOVERNANCE, specialist_results=results))
    assert any(
        escalation.code == EscalationCode.READ_ONLY_VIOLATION for escalation in result.escalations
    )


def test_transaction_execution_request_is_rejected() -> None:
    pack = make_pack(metadata={"execute_transaction": True})
    results = _specialist_results(pack)
    result = run_governance(make_request(pack, AgentName.GOVERNANCE, specialist_results=results))
    assert any(
        escalation.code == EscalationCode.READ_ONLY_VIOLATION for escalation in result.escalations
    )


def test_low_confidence_threshold_triggers_human_review_escalation() -> None:
    pack = make_pack()
    results = _specialist_results(pack)
    result = run_governance(
        make_request(pack, AgentName.GOVERNANCE, specialist_results=results),
        settings=None,
    )
    # Re-run through the service with an explicit high threshold.
    from procureguard.services.governance import review_governance

    outcome = review_governance(pack, results, evidence_min_confidence=1.01)
    assert any(
        escalation.code == EscalationCode.LOW_CONFIDENCE for escalation in outcome.escalations
    )
    assert result.payload["human_review_required"] is True


def test_no_eligible_supplier_escalates() -> None:
    pack = make_pack(quotations=[])
    results = _specialist_results(pack)
    result = run_governance(make_request(pack, AgentName.GOVERNANCE, specialist_results=results))
    assert result.status == AgentStatus.ESCALATED
    assert result.payload["recommendation"] == "escalate"


def test_missing_submittal_prevents_recommendation() -> None:
    pack = make_pack(submittals=[])
    results = _specialist_results(pack)
    result = run_governance(make_request(pack, AgentName.GOVERNANCE, specialist_results=results))
    assert result.payload["recommendation"] != "recommend_for_review"
    assert result.status in {AgentStatus.ESCALATED, AgentStatus.INSUFFICIENT_EVIDENCE}
