"""Synthetic and supplied document ingestion for PDF, CSV, XLSX, JSON, and text.

PDF extraction uses ``import pymupdf`` explicitly. Ingestion is read-only and never
executes document content. Every page and table row becomes evidence with stable
document/page/table/row locators.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pymupdf

from procureguard.core.errors import ErrorCode, IngestionError
from procureguard.schemas.common import DocumentType
from procureguard.schemas.procurement import DocumentPage, DocumentTable, ProcurementDocument

SUPPORTED_SUFFIXES = {".pdf", ".csv", ".xlsx", ".json", ".txt", ".md"}

_TYPE_HINTS: tuple[tuple[tuple[str, ...], DocumentType], ...] = (
    (("rfq", "request-for-quotation"), DocumentType.RFQ),
    (("quotation", "quote", "bid"), DocumentType.SUPPLIER_QUOTATION),
    (("spec", "requirement"), DocumentType.TECHNICAL_SPECIFICATION),
    (("submittal",), DocumentType.SUPPLIER_SUBMITTAL),
    (("schedule", "lead-time", "leadtime"), DocumentType.PROJECT_SCHEDULE),
    (("purchase-order", "purchase_order", "po-"), DocumentType.PURCHASE_ORDER),
    (("catalog", "catalogue"), DocumentType.PRODUCT_CATALOG),
    (("excluded", "exclusion"), DocumentType.EXCLUDED_SCOPE),
)


def infer_document_type(file_name: str) -> DocumentType:
    """Infer a document class from the filename without reading contents."""
    lowered = file_name.casefold()
    for hints, document_type in _TYPE_HINTS:
        if any(hint in lowered for hint in hints):
            return document_type
    return DocumentType.UNKNOWN


def _rows_table(table_id: str, rows: list[list[str]], caption: str | None = None) -> DocumentTable:
    cleaned = [
        [str(cell) for cell in row] for row in rows if any(str(cell).strip() for cell in row)
    ]
    headers = cleaned[0] if cleaned else []
    body = cleaned[1:] if len(cleaned) > 1 else []
    return DocumentTable(table_id=table_id, caption=caption, headers=headers, rows=body)


def _table_text(table: DocumentTable) -> str:
    lines = [" | ".join(table.headers)]
    lines.extend(" | ".join(row) for row in table.rows)
    return "\n".join(line for line in lines if line.strip())


def _ingest_pdf(path: Path, document_id: str, document_type: DocumentType) -> list[DocumentPage]:
    pages: list[DocumentPage] = []
    try:
        with pymupdf.open(path) as document:
            for index, page in enumerate(document, start=1):
                text = page.get_text("text")
                tables: list[DocumentTable] = []
                try:
                    found = page.find_tables()
                    for table_index, table in enumerate(found.tables, start=1):
                        extracted = table.extract()
                        if extracted:
                            tables.append(
                                _rows_table(f"t{table_index}", extracted, caption=f"Page {index}")
                            )
                except Exception:  # pragma: no cover - defensive around optional PDF tables
                    tables = []
                pages.append(DocumentPage(page_number=index, text=text, tables=tables))
    except Exception as exc:
        raise IngestionError(
            f"could not read PDF {path.name!r}",
            details={"document_id": document_id, "reason": type(exc).__name__},
        ) from exc
    if not pages:
        raise IngestionError(
            f"PDF {path.name!r} contained no pages",
            details={"document_id": document_id},
        )
    return pages


def _ingest_csv(path: Path, document_id: str) -> list[DocumentPage]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = [row for row in csv.reader(handle) if any(cell.strip() for cell in row)]
    except OSError as exc:
        raise IngestionError(
            f"could not read CSV {path.name!r}",
            details={"document_id": document_id, "reason": type(exc).__name__},
        ) from exc
    table = _rows_table(f"{document_id}-t1", rows, caption=path.name)
    return [DocumentPage(page_number=1, text=_table_text(table), tables=[table])]


def _ingest_xlsx(path: Path, document_id: str) -> list[DocumentPage]:
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise IngestionError(
            "XLSX ingestion requires pandas and openpyxl",
            details={"document_id": document_id},
        ) from exc
    try:
        sheets = pd.read_excel(path, sheet_name=None, dtype=str, keep_default_na=False)
    except Exception as exc:
        raise IngestionError(
            f"could not read XLSX {path.name!r}",
            details={"document_id": document_id, "reason": type(exc).__name__},
        ) from exc
    pages: list[DocumentPage] = []
    for index, (sheet_name, frame) in enumerate(sheets.items(), start=1):
        headers = [str(column) for column in frame.columns]
        rows = [[str(value) for value in row] for row in frame.itertuples(index=False, name=None)]
        table = DocumentTable(
            table_id=f"sheet-{index}",
            caption=str(sheet_name),
            headers=headers,
            rows=rows,
        )
        pages.append(DocumentPage(page_number=index, text=_table_text(table), tables=[table]))
    if not pages:
        raise IngestionError(
            f"XLSX {path.name!r} contained no sheets",
            details={"document_id": document_id},
        )
    return pages


def _ingest_json(path: Path, document_id: str) -> list[DocumentPage]:
    try:
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IngestionError(
            f"could not read JSON {path.name!r}",
            details={"document_id": document_id, "reason": type(exc).__name__},
        ) from exc
    tables: list[DocumentTable] = []
    if isinstance(payload, list) and payload and all(isinstance(item, dict) for item in payload):
        headers: list[str] = []
        for item in payload:
            for key in item:
                if key not in headers:
                    headers.append(str(key))
        rows = [[str(item.get(header, "")) for header in headers] for item in payload]
        table = DocumentTable(table_id="json-rows", headers=headers, rows=rows)
        tables.append(table)
        text = _table_text(table)
    else:
        text = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
    return [DocumentPage(page_number=1, text=text, tables=tables)]


def _ingest_text(path: Path, document_id: str) -> list[DocumentPage]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise IngestionError(
            f"could not read text file {path.name!r}",
            details={"document_id": document_id, "reason": type(exc).__name__},
        ) from exc
    return [DocumentPage(page_number=1, text=text)]


def ingest_file(
    path: str | Path,
    *,
    document_id: str | None = None,
    document_type: DocumentType | None = None,
    supplier_id: str | None = None,
    synthetic: bool = False,
    max_bytes: int | None = None,
) -> ProcurementDocument:
    """Ingest one supported file into a :class:`ProcurementDocument`.

    Args:
        path: File to ingest.
        document_id: Stable document ID. Defaults to the filename stem.
        document_type: Optional explicit type; otherwise inferred from the filename.
        supplier_id: Optional supplier association.
        synthetic: Mark the document as synthetic. Defaults to ``False``.
        max_bytes: Optional size cap. Oversized files are rejected.

    Raises:
        IngestionError: If the file is missing, unsupported, oversized, or unreadable.
    """
    resolved = Path(path)
    if not resolved.is_file():
        raise IngestionError(
            "file does not exist",
            details={"path": str(resolved)},
            code=ErrorCode.INGESTION_FAILED,
        )
    if max_bytes is not None and resolved.stat().st_size > max_bytes:
        raise IngestionError(
            "file exceeds the configured upload size limit",
            details={"path": str(resolved), "max_bytes": max_bytes},
        )
    suffix = resolved.suffix.casefold()
    if suffix not in SUPPORTED_SUFFIXES:
        raise IngestionError(
            "unsupported ingestion format",
            details={"suffix": suffix, "supported": sorted(SUPPORTED_SUFFIXES)},
            code=ErrorCode.INGESTION_UNSUPPORTED,
        )

    resolved_id = document_id or resolved.stem
    resolved_type = document_type or infer_document_type(resolved.name)
    if suffix == ".pdf":
        pages = _ingest_pdf(resolved, resolved_id, resolved_type)
    elif suffix == ".csv":
        pages = _ingest_csv(resolved, resolved_id)
    elif suffix == ".xlsx":
        pages = _ingest_xlsx(resolved, resolved_id)
    elif suffix == ".json":
        pages = _ingest_json(resolved, resolved_id)
    else:
        pages = _ingest_text(resolved, resolved_id)

    return ProcurementDocument(
        document_id=resolved_id,
        document_type=resolved_type.value,
        title=resolved.name,
        supplier_id=supplier_id,
        source_path=str(resolved),
        pages=pages,
        synthetic=synthetic,
        metadata={"ingested_suffix": suffix, "page_count": len(pages)},
    )
