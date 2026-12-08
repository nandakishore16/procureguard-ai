"""Product Discovery Agent tests over supplied catalogs only."""

from __future__ import annotations

from decimal import Decimal

from procureguard.agents.product_discovery import run as run_product_discovery
from procureguard.schemas.common import AgentName, AgentStatus
from procureguard.schemas.findings import EscalationCode
from procureguard.schemas.procurement import ProductCatalogEntry
from procureguard.services.evidence import EvidenceLedger
from procureguard.services.product_discovery import discover_products
from tests.helpers import catalog, make_pack, make_request


def test_category_filter_returns_only_matches() -> None:
    pack = make_pack(product_catalog=catalog())
    outcome = discover_products(pack, parameters={"category": "ups"})
    assert outcome.status == AgentStatus.OK
    assert {match["product_id"] for match in outcome.payload["matches"]} == {
        "P-UPS-1",
        "P-UPS-2",
    }
    assert outcome.payload["catalog_synthetic"] is True


def test_attribute_constraint_ranks_better_match_first() -> None:
    pack = make_pack(product_catalog=catalog())
    outcome = discover_products(
        pack,
        parameters={"category": "ups", "required_attributes": {"rating_kva": ">=550"}},
    )
    matches = outcome.payload["matches"]
    assert matches[0]["product_id"] == "P-UPS-2"
    assert matches[0]["match_score"] == 1.0


def test_max_price_filters_catalog_entries() -> None:
    pack = make_pack(product_catalog=catalog())
    outcome = discover_products(
        pack,
        parameters={"category": "ups", "max_price": "42000"},
    )
    assert [match["product_id"] for match in outcome.payload["matches"]] == ["P-UPS-1"]


def test_no_match_never_invents_a_product() -> None:
    pack = make_pack(product_catalog=catalog())
    outcome = discover_products(pack, parameters={"category": "generator"})
    assert outcome.payload["matches"] == []
    assert outcome.payload["no_match_reason"]
    assert any(
        escalation.code == EscalationCode.NO_CATALOG_MATCH for escalation in outcome.escalations
    )


def test_missing_catalog_is_insufficient_evidence() -> None:
    pack = make_pack(product_catalog=None)
    outcome = discover_products(pack, parameters={"category": "ups"})
    assert outcome.status == AgentStatus.INSUFFICIENT_EVIDENCE
    assert outcome.payload["matches"] == []


def test_supplied_real_catalog_is_not_marked_synthetic() -> None:
    entry = ProductCatalogEntry(
        catalog_id="CAT-REAL",
        product_id="P-1",
        manufacturer="Vendor",
        category="ups",
        description="UPS",
        reference_price=Decimal("100.00"),
        synthetic=False,
    )
    supplied = catalog([entry])
    supplied.synthetic = False
    pack = make_pack(product_catalog=supplied)
    outcome = discover_products(pack, parameters={"category": "ups"})
    assert outcome.payload["catalog_synthetic"] is False
    assert outcome.payload["matches"][0]["synthetic"] is False


def test_synthetic_pack_catalog_discovery() -> None:
    from procureguard.services.dataset import load_synthetic_pack

    pack = load_synthetic_pack()
    outcome = discover_products(
        pack,
        parameters={"category": "ups", "required_attributes": {"rating_kva": ">=500"}},
    )
    assert len(outcome.payload["matches"]) == 2
    assert outcome.payload["catalog_synthetic"] is True
    assert all("Synthetic" in match["manufacturer"] for match in outcome.payload["matches"])


def test_product_discovery_agent_evidence_is_valid() -> None:
    pack = make_pack(product_catalog=catalog())
    result = run_product_discovery(
        make_request(
            pack,
            AgentName.PRODUCT_DISCOVERY,
            parameters={"category": "ups"},
        )
    )
    EvidenceLedger(pack.evidence).validate_result(result)
    assert result.payload["matches"]


def test_catalog_distinguishes_suitability_and_converts_units() -> None:
    def entry(product_id: str, attributes: dict[str, str]) -> ProductCatalogEntry:
        return ProductCatalogEntry(
            catalog_id="CAT-UNIT",
            product_id=product_id,
            manufacturer="Synthetic Manufacturer",
            category="ups",
            description="Synthetic UPS",
            attributes=attributes,
        )

    pack = make_pack(
        product_catalog=catalog(
            [
                entry("FIT", {"rating": "0.6 MVA", "transfer": "12 ms"}),
                entry("PARTIAL", {"rating": "600 kVA", "transfer": "16 ms"}),
                entry("WEAK", {"rating": "0.4 MVA", "transfer": "12 ms"}),
                entry("GAP", {"rating": "600 kW", "transfer": "12 ms"}),
            ]
        )
    )
    outcome = discover_products(
        pack,
        parameters={
            "required_attributes": {"rating": ">=500 kVA"},
            "optional_attributes": {"transfer": "<=0.015 s"},
        },
    )
    assessments = {item["product_id"]: item for item in outcome.payload["assessments"]}
    assert {key: item["suitability"] for key, item in assessments.items()} == {
        "FIT": "suitable",
        "PARTIAL": "partial",
        "WEAK": "failed",
        "GAP": "insufficient_evidence",
    }
    assert {item["product_id"] for item in outcome.payload["matches"]} == {"FIT", "PARTIAL"}
    ledger = EvidenceLedger(pack.evidence)
    for item in assessments.values():
        for constraint in item["constraints"]:
            assert constraint["actual"] in ledger.require(constraint["evidence_ids"][0]).content
