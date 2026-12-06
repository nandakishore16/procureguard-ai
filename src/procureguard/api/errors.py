"""Safe structured HTTP error responses for the FastAPI adapter."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from procureguard.core.errors import (
    DatasetError,
    ErrorCode,
    EvidenceValidationError,
    IngestionError,
    ProcureGuardError,
    RepositoryError,
)
from procureguard.schemas.envelope import ErrorEnvelope

logger = logging.getLogger(__name__)


def _response(
    status_code: int,
    *,
    code: ErrorCode,
    message: str,
    details: dict | None = None,
) -> JSONResponse:
    envelope = ErrorEnvelope(
        error_code=code,
        message=message,
        details=details or {},
    )
    return JSONResponse(status_code=status_code, content=envelope.model_dump(mode="json"))


def register_exception_handlers(app: FastAPI) -> None:
    """Register handlers that never leak stack traces or secrets."""

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "invalid value")),
                "type": str(error.get("type", "validation_error")),
            }
            for error in exc.errors()
        ]
        return _response(
            422,
            code=ErrorCode.VALIDATION_ERROR,
            message="Request validation failed.",
            details={"errors": errors},
        )

    @app.exception_handler(RepositoryError)
    async def repository_handler(_: Request, exc: RepositoryError) -> JSONResponse:
        status = 404 if exc.code == ErrorCode.RUN_NOT_FOUND else 503
        return _response(status, code=exc.code, message=exc.message, details=exc.details)

    @app.exception_handler(DatasetError)
    async def dataset_handler(_: Request, exc: DatasetError) -> JSONResponse:
        status = 404 if exc.code == ErrorCode.DATASET_NOT_FOUND else 422
        return _response(status, code=exc.code, message=exc.message, details=exc.details)

    @app.exception_handler(IngestionError)
    async def ingestion_handler(_: Request, exc: IngestionError) -> JSONResponse:
        if exc.code == ErrorCode.UPLOAD_TOO_LARGE:
            status = 413
        elif exc.code == ErrorCode.UPLOAD_UNSUPPORTED:
            status = 415
        else:
            status = 400
        return _response(status, code=exc.code, message=exc.message, details=exc.details)

    @app.exception_handler(EvidenceValidationError)
    async def evidence_handler(_: Request, exc: EvidenceValidationError) -> JSONResponse:
        return _response(
            422,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(ProcureGuardError)
    async def procureguard_handler(_: Request, exc: ProcureGuardError) -> JSONResponse:
        return _response(400, code=exc.code, message=exc.message, details=exc.details)

    @app.exception_handler(Exception)
    async def unexpected_handler(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error", exc_info=exc)
        return _response(
            500,
            code=ErrorCode.INTERNAL_ERROR,
            message="An internal error occurred. No sensitive details are exposed.",
        )
