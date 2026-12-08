"""Stage 2 document-to-pack extraction, reconciliation, and downstream tests."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from procureguard.schemas.common import AgentStatus
from procureguard.schemas.procurement import ProcurementDocument
from procureguard.services.evidence import EvidenceLedger
from procureguard.services.pack_builder import build_pack_from_documents
from procureguard.services.workflow import run_workflow

_DOCS_PATH = (
    Path(__file__).resolve().parents[2]
    / "datasets"
    / "synthetic"
    / "stage2-complete"
    / "documents.json"
)


def _document_payloads() -> list[dict]:
    return deepcopy(json.loads(_DOCS_PATH.read_text(encoding="utf-8")))


def _documents() -> list[ProcurementDocument]:
    return [ProcurementDocument.model_validate(item) for item in _document_payloads()]


def _replace_quote_text(
    payloads: list[dict], document_id: str, replacements: list[tuple[str, str]]
) -> None:
    document = next(item for item in payloads if item["document_id"] == document_id)
    page = document["pages"][0]
    text = page["text"]
    for old, new in replacements:
        if old not in text:
            raise AssertionError(f"fixture text {old!r} not found in {document_id}")
        text = text.replace(old, new)
    page["text"] = text


def test_document_pack_builds_complete_pack_with_evidence() -> None:
    build = build_pack_from_documents(_documents())

    assert build.status == "ok"
    assert not [issue for issue in build.issues if issue.blocking]
    pack = build.pack
    assert pack.rfq is not None
    assert len(pack.rfq.line_items) == 4
    assert len(pack.quotations) == 3
    assert len(pack.technical_requirements) == 9
    assert len(pack.submittals) == 3
    assert pack.schedule is not None
    assert len(pack.schedule.tasks) == 3
    assert pack.catalog is not None
    assert pack.synthetic is True
    assert all(record.evidence_id for record in pack.evidence)
    assert build.provenance
    assert all(record.document_id for record in build.provenance)


def test_document_pack_runs_full_workflow_without_manual_json() -> None:
    build = build_pack_from_documents(_documents())
    result = run_workflow(build.pack, run_id="run-stage2-document-pack")

    assert result.status == AgentStatus.ESCALATED
    governance = result.payload["governance"]
    assert governance["recommendation"] == "recommend_for_review"
    assert governance["recommended_supplier_id"] == "SUP-COBALT"
    assert result.payload["bid_leveling"]["ranking"] == [
        "SUP-BEACON",
        "SUP-ATLAS",
        "SUP-COBALT",
    ]
    EvidenceLedger(build.pack.evidence).validate_result(result)


def test_changed_price_and_date_change_recommendation() -> None:
    payloads = _document_payloads()
    # Lower every Atlas line price and shorten the promised delivery so Atlas is both
    # cheaper and on time. Both values exist in the source document.
    _replace_quote_text(
        payloads,
        "DOC-QUOTE-ATLAS-101",
        [
            ("unit price USD 42,000.00", "unit price USD 30,000.00"),
            ("unit price USD 96,000.00", "unit price USD 80,000.00"),
            ("unit price USD 57,500.00", "unit price USD 40,000.00"),
            ("unit price USD 240,000.00", "unit price USD 200,000.00"),
            ("Delivery: 18 weeks", "Delivery: 12 weeks"),
        ],
    )
    build = build_pack_from_documents(
        [ProcurementDocument.model_validate(item) for item in payloads]
    )
    assert build.status == "ok"

    result = run_workflow(build.pack, run_id="run-stage2-price-date-change")
    governance = result.payload["governance"]
    assert governance["recommended_supplier_id"] == "SUP-ATLAS"
    assert result.payload["bid_leveling"]["ranking"][0] == "SUP-ATLAS"

    atlas = next(
        item
        for item in result.payload["bid_leveling"]["evaluations"]
        if item["supplier_id"] == "SUP-ATLAS"
    )
    assert atlas["delivery_weeks"] == 12
    assert atlas["evaluated_total"].startswith("618")


def test_changed_compliance_attribute_changes_downstream_assessment() -> None:
    payloads = _document_payloads()
    # Cobalt's submitted UPS rating is lowered below the mandatory 500 kVA requirement.
    _replace_quote_text(
        payloads,
        "DOC-SUBMITTAL-COBALT-101",
        [("RQ-01: Offered value: 550 kVA", "RQ-01: Offered value: 400 kVA")],
    )
    build = build_pack_from_documents(
        [ProcurementDocument.model_validate(item) for item in payloads]
    )
    result = run_workflow(build.pack, run_id="run-stage2-attribute-change")

    cobalt_report = next(
        report
        for report in result.payload["compliance"]["reports"]
        if report["supplier_id"] == "SUP-COBALT"
    )
    rq01 = next(
        item for item in cobalt_report["assessments"] if item["requirement_id"] == "RQ-01"
    )
    assert rq01["status"] == "non_compliant"
    assert result.payload["governance"]["recommended_supplier_id"] != "SUP-COBALT"


def test_unseen_supplier_names_and_prices_flow_through() -> None:
    payloads = _document_payloads()
    _replace_quote_text(
        payloads,
        "DOC-QUOTE-COBALT-101",
        [
            ("Supplier: Cobalt Electric Supply", "Supplier: Northwind Fabrication"),
            ("Supplier ID: SUP-COBALT", "Supplier ID: SUP-NORTHWIND"),
            ("Quotation: SQ-COBALT-101", "Quotation: SQ-NORTHWIND-777"),
        ],
    )
    _replace_quote_text(
        payloads,
        "DOC-SUBMITTAL-COBALT-101",
        [
            ("Supplier: Cobalt Electric Supply", "Supplier: Northwind Fabrication"),
            ("Supplier ID: SUP-COBALT", "Supplier ID: SUP-NORTHWIND"),
            ("Quotation: SQ-COBALT-101", "Quotation: SQ-NORTHWIND-777"),
        ],
    )
    build = build_pack_from_documents(
        [ProcurementDocument.model_validate(item) for item in payloads]
    )
    assert build.status == "ok"
    assert {quotation.supplier_id for quotation in build.pack.quotations} == {
        "SUP-ATLAS",
        "SUP-BEACON",
        "SUP-NORTHWIND",
    }

    result = run_workflow(build.pack, run_id="run-stage2-unseen-supplier")
    assert result.payload["governance"]["recommended_supplier_id"] == "SUP-NORTHWIND"


def test_missing_documents_yield_insufficient_evidence_not_invented_values() -> None:
    build = build_pack_from_documents([])

    assert build.status == "insufficient_evidence"
    assert build.pack.quotations == []
    assert build.pack.technical_requirements == []
    blocking = [issue for issue in build.issues if issue.blocking]
    assert blocking
    assert any("quotation" in issue.message.casefold() for issue in blocking)


def test_missing_submittals_are_blocking() -> None:
    documents = [doc for doc in _documents() if doc.document_type != "supplier_submittal"]
    build = build_pack_from_documents(documents)

    assert build.status == "insufficient_evidence"
    assert build.pack.submittals == []
    assert any(issue.code == "missing_submittal" and issue.blocking for issue in build.issues)


def test_contradictory_quote_quantity_is_reported() -> None:
    payloads = _document_payloads()
    _replace_quote_text(
        payloads,
        "DOC-QUOTE-COBALT-101",
        [("Line 1 product SYN-UPS-500 quantity 4", "Line 1 product SYN-UPS-500 quantity 6")],
    )
    build = build_pack_from_documents(
        [ProcurementDocument.model_validate(item) for item in payloads]
    )

    assert any(
        issue.code == "contradictory_terms"
        and issue.blocking
        and issue.subject_id == "SQ-COBALT-101:RFQ-01"
        for issue in build.issues
    )


def test_product_mismatch_is_not_silently_reconciled() -> None:
    payloads = _document_payloads()
    _replace_quote_text(
        payloads,
        "DOC-QUOTE-BEACON-101",
        [("Line 1 product SYN-UPS-500", "Line 1 product SYN-UPS-900")],
    )
    build = build_pack_from_documents(
        [ProcurementDocument.model_validate(item) for item in payloads]
    )

    assert any(
        issue.code == "contradictory_terms"
        and issue.field == "product_code"
        and issue.subject_id == "SQ-BEACON-101:RFQ-01"
        for issue in build.issues
    )
