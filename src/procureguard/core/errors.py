"""Stable application errors and machine-readable error codes.

Agents and services raise these exceptions internally. Adapters (HTTP, MCP, UI)
translate them into :class:`procureguard.schemas.envelope.ErrorEnvelope` without
leaking stack traces or secrets.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """Stable error codes returned at API, MCP, and agent boundaries."""

    VALIDATION_ERROR = "validation_error"
    SCHEMA_VERSION_UNSUPPORTED = "schema_version_unsupported"
    EVIDENCE_NOT_FOUND = "evidence_not_found"
    EVIDENCE_QUOTE_MISMATCH = "evidence_quote_mismatch"
    EVIDENCE_LOCATOR_MISMATCH = "evidence_locator_mismatch"
    DUPLICATE_EVIDENCE = "duplicate_evidence"
    DATASET_NOT_FOUND = "dataset_not_found"
    DATASET_INVALID = "dataset_invalid"
    INGESTION_UNSUPPORTED = "ingestion_unsupported"
    INGESTION_FAILED = "ingestion_failed"
    MODEL_NOT_CONFIGURED = "model_not_configured"
    MODEL_OUTPUT_INVALID = "model_output_invalid"
    MODEL_REQUEST_FAILED = "model_request_failed"
    AGENT_INPUT_INVALID = "agent_input_invalid"
    SPECIALIST_OUTPUT_MISSING = "specialist_output_missing"
    DATABASE_ERROR = "database_error"
    DATABASE_UNSUPPORTED = "database_unsupported"
    RUN_NOT_FOUND = "run_not_found"
    UPLOAD_UNSUPPORTED = "upload_unsupported"
    UPLOAD_TOO_LARGE = "upload_too_large"
    INTERNAL_ERROR = "internal_error"


class ProcureGuardError(Exception):
    """Base exception carrying a stable code and safe details."""

    code: ErrorCode = ErrorCode.INTERNAL_ERROR

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        code: ErrorCode | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        if code is not None:
            self.code = code


class EvidenceValidationError(ProcureGuardError):
    """Raised when a finding, escalation, or citation cannot be traced to evidence."""

    code = ErrorCode.EVIDENCE_NOT_FOUND


class IngestionError(ProcureGuardError):
    """Raised when a supplied file cannot be ingested safely."""

    code = ErrorCode.INGESTION_FAILED


class DatasetError(ProcureGuardError):
    """Raised when a synthetic or supplied procurement pack cannot be loaded."""

    code = ErrorCode.DATASET_INVALID


class AgentInputError(ProcureGuardError):
    """Raised when an agent request is structurally valid but semantically unusable."""

    code = ErrorCode.AGENT_INPUT_INVALID


class ModelNotConfiguredError(ProcureGuardError):
    """Raised when a caller explicitly requests a model path without credentials."""

    code = ErrorCode.MODEL_NOT_CONFIGURED


class ModelOutputInvalidError(ProcureGuardError):
    """Raised when model output is not valid structured JSON/schema."""

    code = ErrorCode.MODEL_OUTPUT_INVALID


class ModelRequestError(ProcureGuardError):
    """Raised when a configured model request was attempted but failed."""

    code = ErrorCode.MODEL_REQUEST_FAILED

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=ErrorCode.MODEL_REQUEST_FAILED, details=details)


class RepositoryError(ProcureGuardError):
    """Raised when persistence cannot be completed safely."""

    code = ErrorCode.DATABASE_ERROR


class UnsupportedDatabaseError(RepositoryError):
    """Raised when DATABASE_URL points at a backend that is not provisioned."""

    code = ErrorCode.DATABASE_UNSUPPORTED
