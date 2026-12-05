"""Evidence references and ledger records.

Evidence is stored once with a stable ID and referenced by findings. A reference
must identify the source document and at least one locator (page, table, row,
field, quote, or bounding box).
"""

from __future__ import annotations

from datetime import datetime
from typing import Self

from pydantic import Field, model_validator

from procureguard.schemas.common import StrictModel, TimestampedModel, utc_now


class EvidenceRef(StrictModel):
    """A traceable pointer to content that exists in the supplied pack."""

    evidence_id: str = Field(min_length=1, description="Stable ledger ID.")
    document_id: str = Field(min_length=1, description="Source document or record ID.")
    page: int | None = Field(default=None, ge=1, description="1-based page number.")
    table_id: str | None = Field(default=None, description="Stable table identifier.")
    row_id: str | None = Field(default=None, description="Stable row or line identifier.")
    field: str | None = Field(default=None, description="Field or column name.")
    quote: str | None = Field(default=None, description="Exact source text supporting the claim.")
    bounding_box: tuple[float, float, float, float] | None = Field(
        default=None, description="Optional (x0, y0, x1, y1) page coordinates."
    )

    @model_validator(mode="after")
    def _require_locator(self) -> Self:
        locators = (
            self.page,
            self.table_id,
            self.row_id,
            self.field,
            self.quote,
            self.bounding_box,
        )
        if all(locator is None for locator in locators):
            raise ValueError("evidence reference requires at least one locator")
        return self


class EvidenceRecord(TimestampedModel):
    """Normalized evidence stored once in the ledger."""

    evidence_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    document_type: str = Field(default="unknown")
    page: int | None = Field(default=None, ge=1)
    table_id: str | None = None
    row_id: str | None = None
    field: str | None = None
    quote: str | None = None
    bounding_box: tuple[float, float, float, float] | None = None
    content: str = Field(description="Normalized source content backing this record.")
    source_path: str | None = None
    synthetic: bool = Field(default=True, description="Whether this record is synthetic data.")
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _require_content_and_locator(self) -> Self:
        if not self.content.strip() and not (self.quote or "").strip():
            raise ValueError("evidence record requires non-empty content or quote")
        locators = (
            self.page,
            self.table_id,
            self.row_id,
            self.field,
            self.quote,
            self.bounding_box,
        )
        if all(locator is None for locator in locators):
            raise ValueError("evidence record requires at least one locator")
        return self

    def to_ref(self) -> EvidenceRef:
        """Return the lightweight reference for this record."""
        return EvidenceRef(
            evidence_id=self.evidence_id,
            document_id=self.document_id,
            page=self.page,
            table_id=self.table_id,
            row_id=self.row_id,
            field=self.field,
            quote=self.quote,
            bounding_box=self.bounding_box,
        )
