"""Evidence ledger, normalization, and provenance tests."""

from __future__ import annotations

import pytest

from procureguard.core.errors import ErrorCode, EvidenceValidationError
from procureguard.schemas.evidence import EvidenceRef
from procureguard.services.evidence import (
    EvidenceLedger,
    build_pack_evidence,
    ledger_for_pack,
    page_evidence_id,
    quote_line_evidence_id,
    table_row_evidence_id,
)
from tests.helpers import document, make_pack


def test_normalize_pack_builds_stable_evidence_ids() -> None:
    pack = make_pack()
    ids = {record.evidence_id for record in pack.evidence}
    assert page_evidence_id("DOC-1", 1) in ids
    assert quote_line_evidence_id("Q-SUP-A", "L1") in ids
    assert "ev:requirement:R-RATING" in ids
    assert "ev:task:T-PROC" in ids


def test_normalizing_same_pack_twice_produces_identical_evidence() -> None:
    first = make_pack()
    second = make_pack()

    def stable(records):
        return [record.model_dump(exclude={"created_at"}) for record in records]

    assert stable(first.evidence) == stable(second.evidence)
    assert first.model_dump(exclude={"evidence", "created_at"}) == second.model_dump(
        exclude={"evidence", "created_at"}
    )


def test_build_pack_evidence_creates_table_row_records() -> None:
    doc = document()
    doc.pages[0].tables = []
    from procureguard.schemas.procurement import DocumentTable

    doc.pages[0].tables.append(
        DocumentTable(
            table_id="T1",
            headers=["item", "price"],
            rows=[["UPS", "100.00"], ["ATS", "200.00"]],
        )
    )
    pack = make_pack(documents=[doc])
    ids = {record.evidence_id for record in build_pack_evidence(pack)}
    assert table_row_evidence_id("DOC-1", 1, "T1", 1) in ids
    assert table_row_evidence_id("DOC-1", 1, "T1", 2) in ids


def test_ledger_validates_ref_quote_against_content() -> None:
    pack = make_pack()
    ledger = ledger_for_pack(pack)
    record = ledger.require(page_evidence_id("DOC-1", 1))
    ref = EvidenceRef(
        evidence_id=record.evidence_id,
        document_id=record.document_id,
        page=1,
        quote="Supplier: Test Vendor",
    )
    assert ledger.validate_ref(ref).evidence_id == record.evidence_id


def test_ledger_rejects_quote_that_is_not_in_supplied_content() -> None:
    pack = make_pack()
    ledger = ledger_for_pack(pack)
    ref = EvidenceRef(
        evidence_id=page_evidence_id("DOC-1", 1),
        document_id="DOC-1",
        page=1,
        quote="A quote that was never supplied",
    )
    with pytest.raises(EvidenceValidationError) as excinfo:
        ledger.validate_ref(ref)
    assert excinfo.value.code == ErrorCode.EVIDENCE_QUOTE_MISMATCH


def test_ledger_rejects_locator_mismatch() -> None:
    pack = make_pack()
    ledger = ledger_for_pack(pack)
    ref = EvidenceRef(
        evidence_id=page_evidence_id("DOC-1", 1),
        document_id="DOC-1",
        page=2,
    )
    with pytest.raises(EvidenceValidationError) as excinfo:
        ledger.validate_ref(ref)
    assert excinfo.value.code == ErrorCode.EVIDENCE_LOCATOR_MISMATCH


def test_ledger_rejects_unknown_document_id() -> None:
    pack = make_pack()
    ledger = ledger_for_pack(pack)
    ref = EvidenceRef(
        evidence_id=page_evidence_id("DOC-1", 1),
        document_id="DOC-OTHER",
        page=1,
    )
    with pytest.raises(EvidenceValidationError) as excinfo:
        ledger.validate_ref(ref)
    assert excinfo.value.code == ErrorCode.EVIDENCE_LOCATOR_MISMATCH


def test_ledger_require_rejects_unknown_evidence() -> None:
    ledger = EvidenceLedger([])
    with pytest.raises(EvidenceValidationError, match="not present"):
        ledger.require("ev:missing")


def test_every_synthesized_record_has_a_locator_and_content() -> None:
    pack = make_pack(product_catalog=None)
    for record in pack.evidence:
        assert record.content or record.quote
        assert any(
            locator is not None
            for locator in (
                record.page,
                record.table_id,
                record.row_id,
                record.field,
                record.quote,
                record.bounding_box,
            )
        )
