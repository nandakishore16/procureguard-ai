"""Read-only ingestion tests for PDF, CSV, XLSX, JSON, and text."""

from __future__ import annotations

import json

import pymupdf
import pytest

from procureguard.core.errors import ErrorCode, IngestionError
from procureguard.schemas.common import DocumentType
from procureguard.services.ingestion import infer_document_type, ingest_file


def test_infer_document_type_from_filename() -> None:
    assert infer_document_type("supplier-quotation-atlas.json") == DocumentType.SUPPLIER_QUOTATION
    assert infer_document_type("technical-spec.pdf") == DocumentType.TECHNICAL_SPECIFICATION
    assert infer_document_type("project-schedule.xlsx") == DocumentType.PROJECT_SCHEDULE
    assert infer_document_type("mystery.bin") == DocumentType.UNKNOWN


def test_ingest_csv_creates_page_table_and_text(tmp_path) -> None:
    path = tmp_path / "quotation.csv"
    path.write_text("line,item,price\nL1,UPS,40000.00\nL2,ATS,50000.00\n", encoding="utf-8")
    document = ingest_file(path, synthetic=True)
    assert document.document_type == DocumentType.SUPPLIER_QUOTATION.value
    assert document.synthetic is True
    assert len(document.pages) == 1
    table = document.pages[0].tables[0]
    assert table.headers == ["line", "item", "price"]
    assert table.rows == [["L1", "UPS", "40000.00"], ["L2", "ATS", "50000.00"]]
    assert "UPS" in document.pages[0].text


def test_ingest_xlsx_reads_sheets(tmp_path) -> None:
    import pandas as pd

    path = tmp_path / "requirements.xlsx"
    frame = pd.DataFrame({"requirement": ["R1", "R2"], "value": ["500", "96"]})
    frame.to_excel(path, index=False)
    document = ingest_file(path)
    assert document.document_type == DocumentType.TECHNICAL_SPECIFICATION.value
    table = document.pages[0].tables[0]
    assert table.headers == ["requirement", "value"]
    assert table.rows == [["R1", "500"], ["R2", "96"]]


def test_ingest_json_list_becomes_table(tmp_path) -> None:
    path = tmp_path / "catalog.json"
    path.write_text(
        json.dumps([{"product": "P1", "price": "10.00"}, {"product": "P2", "price": "20.00"}]),
        encoding="utf-8",
    )
    document = ingest_file(path)
    assert document.document_type == DocumentType.PRODUCT_CATALOG.value
    table = document.pages[0].tables[0]
    assert table.headers == ["product", "price"]
    assert len(table.rows) == 2


def test_ingest_text_document(tmp_path) -> None:
    path = tmp_path / "rfq-notes.txt"
    path.write_text("Required on site date: 2027-03-15\n", encoding="utf-8")
    document = ingest_file(path)
    assert document.document_type == DocumentType.RFQ.value
    assert "2027-03-15" in document.pages[0].text


def test_ingest_pdf_preserves_page_text(tmp_path) -> None:
    path = tmp_path / "quotation-atlas.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Supplier: Atlas Grid Systems\nQuotation: Q-ATLAS")
    pdf.save(path)
    pdf.close()

    document = ingest_file(path)
    assert document.document_type == DocumentType.SUPPLIER_QUOTATION.value
    assert len(document.pages) == 1
    assert "Atlas Grid Systems" in document.pages[0].text


def test_ingest_rejects_missing_file(tmp_path) -> None:
    with pytest.raises(IngestionError) as excinfo:
        ingest_file(tmp_path / "does-not-exist.csv")
    assert excinfo.value.code == ErrorCode.INGESTION_FAILED


def test_ingest_rejects_unsupported_format(tmp_path) -> None:
    path = tmp_path / "drawing.dwg"
    path.write_text("binary-ish", encoding="utf-8")
    with pytest.raises(IngestionError) as excinfo:
        ingest_file(path)
    assert excinfo.value.code == ErrorCode.INGESTION_UNSUPPORTED


def test_ingest_rejects_oversized_file(tmp_path) -> None:
    path = tmp_path / "large.txt"
    path.write_text("x" * 128, encoding="utf-8")
    with pytest.raises(IngestionError, match="size limit"):
        ingest_file(path, max_bytes=16)
