"""Telemetry contracts for deterministic and model-backed agent runs."""

from __future__ import annotations

from decimal import Decimal
from typing import Self

from pydantic import Field, model_validator

from procureguard.schemas.common import StrictModel, ValidationOutcome


class Telemetry(StrictModel):
    """Runtime telemetry captured for every agent invocation.

    Token and cost fields are ``None`` when the provider did not report usage.
    Never synthesize token counts or costs.
    """

    model: str | None = Field(default=None, description="Model identifier, if a model ran.")
    prompt_version: str | None = Field(default=None)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    estimated_cost_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    latency_ms: float = Field(ge=0.0, description="Measured wall-clock latency.")
    retries: int = Field(default=0, ge=0)
    model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    validation_outcome: ValidationOutcome
    notes: str | None = None
    model_attempted: bool = Field(
        default=False,
        description="True when a model request was attempted (including failed attempts).",
    )
    model_succeeded: bool = Field(
        default=False,
        description="True when at least one model request completed successfully.",
    )
    model_failed: bool = Field(
        default=False,
        description="True when a model request was attempted but failed safely.",
    )

    @model_validator(mode="after")
    def _usage_pair_is_consistent(self) -> Self:
        if self.model_calls == 0 and (
            self.input_tokens is not None or self.output_tokens is not None
        ):
            raise ValueError("token usage cannot be present when no model call occurred")
        if self.model_succeeded and self.model_calls == 0:
            raise ValueError("model_succeeded requires model_calls > 0")
        if (self.model_attempted or self.model_failed) and self.model_calls == 0:
            # Allow attempted/failed with 0? no - a call was attempted; represent as 1 attempt.
            # Keep strict to avoid ambiguity.
            raise ValueError("model_attempted/model_failed requires model_calls > 0")
        if self.input_tokens is None and self.output_tokens is not None:
            raise ValueError("output_tokens requires input_tokens when usage is reported")
        return self
