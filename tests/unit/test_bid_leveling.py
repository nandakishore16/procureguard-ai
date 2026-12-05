"""Bid Leveling Agent tests with deterministic Decimal arithmetic."""

from __future__ import annotations

from decimal import Decimal

from procureguard.agents.bid_leveling import run as run_bid_leveling
from procureguard.schemas.common import AgentName, AgentStatus
from procureguard.schemas.findings import EscalationCode
from procureguard.services.bid_leveling import evaluate_bids
from procureguard.services.evidence import EvidenceLedger, quote_line_evidence_id
from tests.helpers import line, make_pack, make_request, quotation


def test_evaluated_total_includes_tax_freight_and_exclusions() -> None:
    from procureguard.schemas.procurement import ScopeExclusion

    quote = quotation(
        lines=[line(unit_price="100.00", quantity="2")],
        tax_rate="0.10",
        tax_included=False,
        freight_cost="30.00",
        freight_included=False,
        exclusions=[
            ScopeExclusion(
                exclusion_id="EX-1",
                description="Install",
                estimated_cost=Decimal("5.00"),
            )
        ],
    )
    outcome = evaluate_bids(make_pack(quotations=[quote]))
    evaluation = outcome.payload["evaluations"][0]
    assert evaluation["subtotal"] == "200.00"
    assert evaluation["tax_cost"] == "20.00"
    assert evaluation["freight_cost"] == "30.00"
    assert evaluation["exclusions_cost"] == "5.00"
    assert evaluation["evaluated_total"] == "255.00"
    assert evaluation["eligible"] is True


def test_missing_unit_price_disqualifies_without_inventing_a_value() -> None:
    pack = make_pack(
        quotations=[
            quotation("SUP-A", lines=[line(unit_price=None)]),
            quotation("SUP-B", lines=[line(unit_price="150.00")]),
        ]
    )
    outcome = evaluate_bids(pack)
    by_supplier = {item["supplier_id"]: item for item in outcome.payload["evaluations"]}
    assert by_supplier["SUP-A"]["eligible"] is False
    assert by_supplier["SUP-A"]["evaluated_total"] == "0.00"
    assert any(
        escalation.code == EscalationCode.MISSING_PRICE for escalation in outcome.escalations
    )
    assert outcome.payload["ranking"] == ["SUP-B"]
    assert outcome.status == AgentStatus.ESCALATED


def test_lowest_complete_bid_is_ranked_first() -> None:
    pack = make_pack(
        quotations=[
            quotation("SUP-A", lines=[line(unit_price="100.00")]),
            quotation("SUP-B", lines=[line(unit_price="80.00")]),
            quotation("SUP-C", lines=[line(unit_price="120.00")]),
        ]
    )
    outcome = evaluate_bids(pack)
    assert outcome.payload["ranking"] == ["SUP-B", "SUP-A", "SUP-C"]
    assert outcome.payload["lowest_evaluated_supplier_id"] == "SUP-B"


def test_unseen_supplier_prices_drive_ranking() -> None:
    pack = make_pack(
        pack_id="pack-unseen-prices",
        quotations=[
            quotation("SUP-Z", lines=[line(unit_price="50.00")]),
            quotation("SUP-Y", lines=[line(unit_price="90.00")]),
        ],
    )
    outcome = evaluate_bids(pack)
    assert outcome.payload["ranking"] == ["SUP-Z", "SUP-Y"]


def test_incompatible_units_block_ranking() -> None:
    pack = make_pack(
        quotations=[
            quotation("SUP-A", lines=[line(unit="ea", unit_price="100.00")]),
            quotation("SUP-B", lines=[line(unit="lot", unit_price="100.00")]),
        ]
    )
    outcome = evaluate_bids(pack)
    assert any(
        escalation.code == EscalationCode.INCOMPATIBLE_UNITS for escalation in outcome.escalations
    )
    assert outcome.payload["ranking"] == []
    assert outcome.status == AgentStatus.ESCALATED


def test_currency_mismatch_blocks_comparison() -> None:
    pack = make_pack(
        quotations=[
            quotation("SUP-A", currency="USD", lines=[line(unit_price="100.00")]),
            quotation("SUP-B", currency="EUR", lines=[line(unit_price="100.00")]),
        ]
    )
    outcome = evaluate_bids(pack)
    assert any(
        escalation.code == EscalationCode.CURRENCY_MISMATCH for escalation in outcome.escalations
    )
    assert outcome.payload["ranking"] == ["SUP-A"]


def test_ambiguous_tax_terms_disqualify_bid() -> None:
    pack = make_pack(
        quotations=[
            quotation("SUP-A", tax_rate=None, tax_included=False),
        ]
    )
    outcome = evaluate_bids(pack)
    assert any(
        escalation.code == EscalationCode.AMBIGUOUS_SCOPE for escalation in outcome.escalations
    )
    assert outcome.payload["evaluations"][0]["eligible"] is False


def test_ambiguous_freight_terms_disqualify_bid() -> None:
    pack = make_pack(
        quotations=[
            quotation("SUP-A", freight_included=False, freight_cost=None),
        ]
    )
    outcome = evaluate_bids(pack)
    assert any(
        escalation.code == EscalationCode.AMBIGUOUS_SCOPE for escalation in outcome.escalations
    )
    assert outcome.payload["evaluations"][0]["eligible"] is False


def test_exclusion_without_cost_blocks_reconciliation() -> None:
    from procureguard.schemas.procurement import ScopeExclusion

    pack = make_pack(
        quotations=[
            quotation(
                "SUP-A",
                exclusions=[
                    ScopeExclusion(exclusion_id="EX-1", description="Install", estimated_cost=None)
                ],
            )
        ]
    )
    outcome = evaluate_bids(pack)
    assert any(
        escalation.code == EscalationCode.MISSING_PRICE for escalation in outcome.escalations
    )
    assert outcome.payload["ranking"] == []


def test_no_quotations_escalates_no_eligible_supplier() -> None:
    pack = make_pack(quotations=[])
    outcome = evaluate_bids(pack)
    assert outcome.status == AgentStatus.ESCALATED
    assert any(
        escalation.code == EscalationCode.NO_ELIGIBLE_SUPPLIER for escalation in outcome.escalations
    )


def test_synthetic_pack_ranking_and_totals() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    outcome = evaluate_bids(pack)
    evaluations = {item["supplier_id"]: item for item in outcome.payload["evaluations"]}
    assert evaluations["SUP-ATLAS"]["evaluated_total"] == "786487.50"
    assert evaluations["SUP-COBALT"]["evaluated_total"] == "813200.00"
    assert evaluations["SUP-BEACON"]["eligible"] is False
    assert outcome.payload["ranking"] == ["SUP-ATLAS", "SUP-COBALT"]


def test_agent_result_evidence_is_valid_and_decimal_serialized() -> None:
    pack = make_pack(
        quotations=[
            quotation("SUP-A", lines=[line(unit_price="100.00", quantity="3")]),
        ]
    )
    result = run_bid_leveling(make_request(pack, AgentName.BID_LEVELING))
    EvidenceLedger(pack.evidence).validate_result(result)
    evaluation = result.payload["evaluations"][0]
    assert evaluation["evaluated_total"] == "300.00"
    assert Decimal(evaluation["evaluated_total"]) == Decimal("300.00")
    assert quote_line_evidence_id("Q-SUP-A", "L1") in evaluation["evidence_ids"]
