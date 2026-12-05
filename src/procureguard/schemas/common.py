"""Shared enums, schema versioning, and strict base models."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1.0.0"
"""Version of the cross-agent JSON contract.

Bump this for any breaking change. Never silently change field meaning.
"""


class StrictModel(BaseModel):
    """Base model that rejects unknown fields and trims strings."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        str_strip_whitespace=True,
    )


class AgentName(StrEnum):
    """Names of independently callable agents and the deterministic workflow."""

    DOCUMENT_INTELLIGENCE = "document_intelligence"
    BID_LEVELING = "bid_leveling"
    COMPLIANCE = "compliance"
    SCHEDULE_RISK = "schedule_risk"
    GOVERNANCE = "governance"
    PRODUCT_DISCOVERY = "product_discovery"
    WORKFLOW = "workflow"


class AgentStatus(StrEnum):
    """Terminal status of one agent invocation."""

    OK = "ok"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    ESCALATED = "escalated"
    ERROR = "error"


class FindingStatus(StrEnum):
    """Outcome of a deterministic check or extraction claim."""

    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class Severity(StrEnum):
    """Escalation and risk severity."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DocumentType(StrEnum):
    """Supported procurement document classes."""

    RFQ = "rfq"
    SUPPLIER_QUOTATION = "supplier_quotation"
    TECHNICAL_SPECIFICATION = "technical_specification"
    SUPPLIER_SUBMITTAL = "supplier_submittal"
    PROJECT_SCHEDULE = "project_schedule"
    PURCHASE_ORDER = "purchase_order"
    PRODUCT_CATALOG = "product_catalog"
    EXCLUDED_SCOPE = "excluded_scope"
    UNKNOWN = "unknown"


class ValidationOutcome(StrEnum):
    """Post-validation result recorded in telemetry."""

    PASSED = "passed"
    FAILED = "failed"
    NOT_APPLICABLE = "not_applicable"


def validate_currency(value: str) -> str:
    """Validate and normalize an ISO 4217-style currency code."""
    normalized = value.strip().upper()
    if len(normalized) != 3 or not normalized.isalpha():
        raise ValueError("currency must be a three-letter ISO 4217 code")
    return normalized


Money = Annotated[Decimal, Field(max_digits=18, decimal_places=2)]
Quantity = Annotated[Decimal, Field(max_digits=18, decimal_places=4)]
Rate = Annotated[Decimal, Field(ge=Decimal("0"), le=Decimal("1"), decimal_places=6)]
Currency = Annotated[str, AfterValidator(validate_currency)]


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Reject naive datetimes and normalize aware ones to UTC."""
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(UTC)


class TimestampedModel(StrictModel):
    """Base model with a validated UTC timestamp helper."""

    @field_validator("created_at", "timestamp", check_fields=False)
    @classmethod
    def _utc_timestamps(cls, value: datetime) -> datetime:
        return ensure_utc(value)
