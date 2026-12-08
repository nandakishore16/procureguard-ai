"""Stage 1 regressions: value-level evidence, confidence, governance, MCP controls.

These tests lock in the audit fixes for:
- D3 fabricated values paired with a real quote/evidence ID
- D4/D4b misleading confidence and recommendation/status contradictions
- D8 loose MCP run_id/parameters validation
- D12 attempted-vs-succeeded model telemetry
"""

from __future__ import annotations

import asyncio

import pytest
from fastmcp import Client

from procureguard.agents.document_intelligence import run as run_document
from procureguard.core.errors import EvidenceValidationError, ModelRequestError
from procureguard.mcp_server.server import create_mcp_server
from procureguard.persistence.repository import SqliteProcurementRepository
from procureguard.schemas.common import AgentName
from procureguard.services.document_intelligence import extract_documents
from procureguard.services.evidence import EvidenceLedger
from procureguard.services.governance import review_governance
from tests.helpers import document, make_pack, make_request

# ---------------------------------------------------------------------------
# D3: value-to-source validation
# ---------------------------------------------------------------------------


def _price_fact(result):
    for extracted in result.payload["documents"]:
        for fact in extracted["facts"]:
            if fact["fact_type"] == "price":
                return fact
    raise AssertionError("test fixture produced no price fact")


def test_fabricated_value_with_real_quote_is_rejected() -> None:
    """A valid evidence ID and quote must not shelter a fabricated value."""
    pack = make_pack()
    result = run_document(make_request(pack, AgentName.DOCUMENT_INTELLIGENCE))
    payload = result.payload
    fact = _price_fact(result)
    assert fact["source_quote"]
    fact["value"] = "99999.99"
    fact["normalized_value"] = "99999.99"
    tampered = result.model_copy(update={"payload": payload})

    with pytest.raises(EvidenceValidationError) as excinfo:
        EvidenceLedger(pack.evidence).validate_result(tampered)
    assert "value_issues" in excinfo.value.details
    assert excinfo.value.details["value_issues"][0]["fact_id"] == fact["fact_id"]


def test_fact_with_mismatched_page_locator_is_rejected() -> None:
    """A fact whose page contradicts the cited record is not accepted."""
    pack = make_pack()
    result = run_document(make_request(pack, AgentName.DOCUMENT_INTELLIGENCE))
    payload = result.payload
    fact = _price_fact(result)
    fact["page"] = 99
    tampered = result.model_copy(update={"payload": payload})

    with pytest.raises(EvidenceValidationError) as excinfo:
        EvidenceLedger(pack.evidence).validate_result(tampered)
    reasons = excinfo.value.details["value_issues"][0]["reasons"]
    assert any("page" in reason for reason in reasons)


def test_value_comparison_is_boundary_aware_for_identifiers() -> None:
    """Substring matching must not accept ``SYN-1`` as support for ``SYN-10``."""
    from procureguard.schemas.agents import FactType
    from procureguard.services.fact_validation import value_supported_by_text

    assert value_supported_by_text(FactType.PRODUCT, "SYN-1", "SYN-1", "product SYN-1 x")
    assert not value_supported_by_text(FactType.PRODUCT, "SYN-10", "SYN-10", "product SYN-1 x")


# ---------------------------------------------------------------------------
# D4: evidence-derived confidence for incomplete extraction
# ---------------------------------------------------------------------------


def test_incomplete_extraction_confidence_is_below_perfect() -> None:
    """Missing required fields must lower confidence instead of yielding 1.0."""
    incomplete = document(
        text=(
            "Supplier: Test Vendor\n"
            "Quotation: Q-SUP-A\n"
            "Issued date: 2026-12-01\n"
            "Product SYN-1 quantity 2 unit ea\n"
            "Delivery: 10 weeks"
        )
    )
    pack = make_pack(documents=[incomplete])
    outcome = extract_documents(pack)
    assert outcome.confidence is not None
    assert outcome.confidence.score < 1.0
    assert outcome.confidence.components.source_completeness < 1.0
    assert any("unit_price" in item for item in outcome.payload["missing_information"])


def test_failed_model_attempt_is_recorded_distinct_from_success() -> None:
    """An attempted but failed model call must not be reported as model_used."""

    class FailingExtractor:
        def extract(self, **kwargs):
            raise ModelRequestError("provider unavailable")

    pack = make_pack()
    outcome = extract_documents(pack, use_model=True, extractor=FailingExtractor())
    payload = outcome.payload
    assert payload["model_attempted"] is True
    assert payload["model_succeeded"] is False
    assert payload["model_failed"] is True
    assert payload["model_used"] is False
    assert outcome.model_attempted is True
    assert outcome.model_succeeded is False
    assert outcome.model_failed is True
    assert outcome.model_result is not None
    assert outcome.model_result.get("error")


# ---------------------------------------------------------------------------
# D4b: recommendation/status contradictions
# ---------------------------------------------------------------------------


def _synthetic_specialists():
    from procureguard.agents.bid_leveling import run as run_bid
    from procureguard.agents.compliance import run as run_compliance
    from procureguard.agents.schedule_risk import run as run_schedule
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    results = [
        run_bid(make_request(pack, AgentName.BID_LEVELING)),
        run_compliance(make_request(pack, AgentName.COMPLIANCE)),
        run_schedule(make_request(pack, AgentName.SCHEDULE_RISK)),
    ]
    return pack, results


def test_assessment_wide_blocking_prevents_recommendation() -> None:
    """A pack-level blocking escalation cannot coexist with recommend_for_review."""
    pack, results = _synthetic_specialists()
    outcome = review_governance(pack, results, evidence_min_confidence=1.01)
    assert any(escalation.blocking for escalation in outcome.escalations)
    assert outcome.payload["recommendation"] != "recommend_for_review"
    assert outcome.payload["recommended_supplier_id"] is None
    assert outcome.status.value != "ok"


def test_status_cannot_be_ok_with_blocking_escalations() -> None:
    """Status and recommendation stay consistent even for low-confidence cases."""
    pack, results = _synthetic_specialists()
    outcome = review_governance(pack, results, evidence_min_confidence=1.01)
    has_blocking = any(escalation.blocking for escalation in outcome.escalations)
    assert not (has_blocking and outcome.status.value == "ok")


# ---------------------------------------------------------------------------
# D8: MCP control validation
# ---------------------------------------------------------------------------


def _run(coro):
    return asyncio.run(coro)


def _make_server(tmp_path):
    repository = SqliteProcurementRepository.from_url(
        f"sqlite:///{(tmp_path / 'mcp.db').as_posix()}"
    )
    return create_mcp_server(repository=repository)


def _error_text(response) -> str:
    return "\n".join(getattr(block, "text", "") for block in response.content)


def test_mcp_rejects_malformed_run_id_with_structured_error(tmp_path) -> None:
    async def scenario():
        async with Client(_make_server(tmp_path)) as client:
            return await client.call_tool(
                "level_supplier_bids",
                {"dataset_id": "dc-electrical-01", "run_id": "bad run id"},
                raise_on_error=False,
            )

    response = _run(scenario())
    assert response.is_error is True
    text = _error_text(response)
    assert "validation_error" in text
    assert "internal_error" not in text


def test_mcp_rejects_unknown_parameters_with_structured_error(tmp_path) -> None:
    async def scenario():
        async with Client(_make_server(tmp_path)) as client:
            return await client.call_tool(
                "level_supplier_bids",
                {"dataset_id": "dc-electrical-01", "parameters": {"bogus": True}},
                raise_on_error=False,
            )

    response = _run(scenario())
    assert response.is_error is True
    text = _error_text(response)
    assert "validation_error" in text
    assert "bogus" in text
    assert "internal_error" not in text
