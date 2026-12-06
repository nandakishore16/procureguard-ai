"""Safe local document upload handling.

Uploads are written to a local artifacts directory, never executed, and validated
for filename, extension, and size before ingestion.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from procureguard.core.errors import ErrorCode, IngestionError
from procureguard.services.ingestion import SUPPORTED_SUFFIXES

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(filename: str) -> str:
    """Return a safe basename with a supported, lower-case extension."""
    basename = Path(filename).name.strip()
    if not basename or basename in {".", ".."}:
        raise IngestionError(
            "uploaded filename is empty or unsafe",
            code=ErrorCode.UPLOAD_UNSUPPORTED,
        )
    suffix = Path(basename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise IngestionError(
            "uploaded file type is not supported",
            details={"suffix": suffix, "supported": sorted(SUPPORTED_SUFFIXES)},
            code=ErrorCode.UPLOAD_UNSUPPORTED,
        )
    stem = _SAFE_NAME.sub("_", Path(basename).stem).strip("._-") or "upload"
    safe = f"{stem[:120]}{suffix}"
    return safe


def save_upload_bytes(
    data: bytes,
    filename: str,
    destination: str | Path,
    *,
    max_bytes: int,
) -> Path:
    """Write sanitized upload bytes with a collision-resistant local name."""
    if len(data) > max_bytes:
        raise IngestionError(
            "uploaded file exceeds the configured size limit",
            details={"max_bytes": max_bytes, "received_bytes": len(data)},
            code=ErrorCode.UPLOAD_TOO_LARGE,
        )
    safe_name = sanitize_filename(filename)
    directory = Path(destination)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{uuid.uuid4().hex[:12]}-{safe_name}"
    target.write_bytes(data)
    return target
