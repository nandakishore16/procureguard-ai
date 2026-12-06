"""Safe local document upload and ingestion route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile

from procureguard.api.deps import get_app_settings
from procureguard.config import Settings
from procureguard.core.errors import ErrorCode, IngestionError
from procureguard.schemas.api import UploadResponse
from procureguard.schemas.procurement import ProcurementPackInput
from procureguard.services.evidence import normalize_pack
from procureguard.services.ingestion import ingest_file
from procureguard.services.uploads import save_upload_bytes

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])

_CHUNK_SIZE = 1024 * 1024


@router.post(
    "/upload",
    response_model=UploadResponse,
    summary="Upload one procurement document",
    description=(
        "Accepts PDF, CSV, XLSX, JSON, text, or Markdown. The file is size-capped, "
        "filename-sanitized, stored locally, and ingested read-only. Document content "
        "is never executed."
    ),
)
async def upload_document(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_app_settings),
) -> UploadResponse:
    """Validate, store, and ingest one uploaded document."""
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = bytearray()
    while chunk := await file.read(_CHUNK_SIZE):
        data.extend(chunk)
        if len(data) > max_bytes:
            raise IngestionError(
                "uploaded file exceeds the configured size limit",
                details={"max_bytes": max_bytes, "max_upload_mb": settings.max_upload_mb},
                code=ErrorCode.UPLOAD_TOO_LARGE,
            )
    if not data:
        raise IngestionError(
            "uploaded file is empty",
            details={"filename": file.filename},
            code=ErrorCode.UPLOAD_UNSUPPORTED,
        )

    stored_path = save_upload_bytes(
        bytes(data),
        file.filename or "upload",
        settings.artifacts_dir / "uploads",
        max_bytes=max_bytes,
    )
    document = ingest_file(stored_path, synthetic=False, max_bytes=max_bytes)
    pack = normalize_pack(
        ProcurementPackInput(
            pack_id=f"upload-{document.document_id}",
            title=document.title,
            synthetic=False,
            documents=[document],
        )
    )
    return UploadResponse(
        filename=file.filename or stored_path.name,
        stored_path=str(stored_path),
        document=document,
        evidence_count=len(pack.evidence),
        synthetic=False,
    )
