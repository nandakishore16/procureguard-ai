"""LangGraph orchestration routing and failure-path tests."""

from __future__ import annotations

import pytest

from procureguard.core.errors import AgentInputError
from procureguard.schemas.agents import RecommendationStatus
from procureguard.schemas.common import AgentStatus
from procureguard.schemas.procurement import ProcurementPackInput
from procureguard.services import orchestration
from procureguard.services.dataset import load_synthetic_pack
from procureguard.services.evidence import normalize_pack
from procureguard.services.orchestration import run_graph_workflow
from tests.helpers import catalog, make_pack


def test_synthetic_assessment_routes_to_human_review() -> None:
    """The complete graph reaches governance and returns an advisory recommendation."""
    result = run_graph_workflow(load_synthetic_pack(), run_id="run-graph-success")

    assert result.status == AgentStatus.ESCALATED
    assert result.payload["governance"]["recommendation"] == "recommend_for_review"
    assert result.payload["governance"]["recommended_supplier_id"] == "SUP-COBALT"
    assert result.payload["governance"]["human_review_required"] is True
    assert result.payload["input_issues"] == []
    assert result.payload["errors"] == []
    assert result.payload["product_discovery"] is None
    assert result.contradictions
    assert result.confidence is not None


def test_incomplete_input_routes_directly_to_escalation() -> None:
    """A pack with no evidence or quotations never reaches specialist execution."""
    empty_pack = normalize_pack(ProcurementPackInput(pack_id="empty", title="Empty Pack"))

    result = run_graph_workflow(empty_pack, run_id="run-incomplete")

    assert result.status == AgentStatus.INSUFFICIENT_EVIDENCE
    assert result.payload["input_issues"]
    assert result.payload["governance"]["recommendation"] == RecommendationStatus.ESCALATE.value
    assert result.payload["governance"]["human_review_required"] is True
    assert result.payload["bid_leveling"]["evaluations"] == []


def test_specialist_failure_stops_the_graph_with_a_safe_error(monkeypatch) -> None:
    """A failing specialist is converted to a structured error and a human escalation."""
    pack = make_pack()

    def failing_bid_leveling(*args, **kwargs):
        raise AgentInputError("bid input could not be evaluated")

    monkeypatch.setattr(orchestration, "run_bid_leveling", failing_bid_leveling)

    result = run_graph_workflow(pack, run_id="run-specialist-failure")

    assert result.status == AgentStatus.ERROR
    assert result.payload["errors"][0]["error_code"] == "agent_input_invalid"
    assert result.payload["errors"][0]["agent_name"] == "bid_leveling"
    assert result.payload["governance"]["recommendation"] == RecommendationStatus.ESCALATE.value
    assert result.payload["compliance"]["reports"] == []
    assert result.payload["governance"]["specialist_statuses"] == {}


def test_governance_failure_blocks_the_recommendation(monkeypatch) -> None:
    """Governance failures fail closed instead of producing a supplier recommendation."""
    pack = make_pack()

    def failing_governance(*args, **kwargs):
        raise RuntimeError("unexpected reviewer failure")

    monkeypatch.setattr(orchestration, "run_governance", failing_governance)

    result = run_graph_workflow(pack, run_id="run-governance-failure")

    assert result.status == AgentStatus.ERROR
    assert result.payload["errors"][0]["error_code"] == "internal_error"
    assert result.payload["governance"]["recommendation"] == RecommendationStatus.ESCALATE.value
    assert result.payload["governance"]["recommended_supplier_id"] is None


def test_product_discovery_runs_only_when_requested() -> None:
    """Discovery is conditional on a supplied catalog and discovery parameters."""
    pack = make_pack(product_catalog=catalog())

    without_discovery = run_graph_workflow(pack, run_id="run-no-discovery")
    assert without_discovery.payload["product_discovery"] is None

    with_discovery = run_graph_workflow(
        pack,
        run_id="run-discovery",
        parameters={"category": "ups", "max_price": "45000"},
    )
    payload = with_discovery.payload["product_discovery"]
    assert payload is not None
    assert payload["matches"]
    assert all(match["synthetic"] is True for match in payload["matches"])
    assert all(match["catalog_id"] == "CAT-1" for match in payload["matches"])


def test_unseen_scenario_changes_the_recommendation() -> None:
    """The graph recommends based on data, not on synthetic supplier identifiers."""
    pack = make_pack()
    result = run_graph_workflow(pack, run_id="run-unseen-graph")
    assert result.payload["governance"]["recommended_supplier_id"] == "SUP-A"


@pytest.mark.parametrize("include_discovery", [False, True])
def test_graph_is_deterministic_for_same_input(include_discovery: bool) -> None:
    """Core payloads and evidence references are stable across runs."""
    pack = make_pack(product_catalog=catalog())
    parameters = {"category": "ups"} if include_discovery else {}

    first = run_graph_workflow(pack, run_id="run-det-a", parameters=parameters)
    second = run_graph_workflow(pack, run_id="run-det-b", parameters=parameters)

    assert first.payload == second.payload
    assert [finding.finding_id for finding in first.findings] == [
        finding.finding_id for finding in second.findings
    ]
    assert [escalation.escalation_id for escalation in first.escalations] == [
        escalation.escalation_id for escalation in second.escalations
    ]
