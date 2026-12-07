"""Local telemetry helpers: measured latency, reported tokens, configured cost.

No token count is synthesized. If a provider does not report usage, the token and
cost fields stay ``None``.
"""

from __future__ import annotations

import time
from decimal import Decimal

from procureguard.schemas.common import ValidationOutcome
from procureguard.schemas.telemetry import Telemetry

_MILLION = Decimal("1000000")
_COST_QUANTUM = Decimal("0.000001")


class Stopwatch:
    """Measure wall-clock latency in milliseconds."""

    def __init__(self) -> None:
        self._started = time.perf_counter()

    def elapsed_ms(self) -> float:
        """Return elapsed milliseconds rounded to three decimals."""
        return round((time.perf_counter() - self._started) * 1000.0, 3)


def estimate_cost_usd(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    input_cost_per_million_usd: Decimal,
    output_cost_per_million_usd: Decimal,
) -> Decimal | None:
    """Estimate cost only when both token counts are reported."""
    if input_tokens is None or output_tokens is None:
        return None
    cost = (
        Decimal(input_tokens) / _MILLION * input_cost_per_million_usd
        + Decimal(output_tokens) / _MILLION * output_cost_per_million_usd
    )
    return cost.quantize(_COST_QUANTUM)


def deterministic_telemetry(
    *,
    latency_ms: float,
    validation_outcome: ValidationOutcome = ValidationOutcome.PASSED,
    notes: str = "Deterministic core; no model call.",
) -> Telemetry:
    """Build telemetry for a deterministic agent run."""
    return Telemetry(
        model=None,
        prompt_version=None,
        input_tokens=None,
        output_tokens=None,
        estimated_cost_usd=Decimal("0"),
        latency_ms=latency_ms,
        retries=0,
        model_calls=0,
        tool_calls=0,
        validation_outcome=validation_outcome,
        notes=notes,
        model_attempted=False,
        model_succeeded=False,
        model_failed=False,
    )


def model_telemetry(
    *,
    model: str,
    prompt_version: str,
    latency_ms: float,
    input_tokens: int | None,
    output_tokens: int | None,
    input_cost_per_million_usd: Decimal,
    output_cost_per_million_usd: Decimal,
    validation_outcome: ValidationOutcome = ValidationOutcome.PASSED,
    retries: int = 0,
    model_calls: int = 1,
    notes: str | None = None,
    model_attempted: bool = True,
    model_succeeded: bool = True,
    model_failed: bool = False,
) -> Telemetry:
    """Build telemetry for a model-backed run using reported usage only."""
    return Telemetry(
        model=model,
        prompt_version=prompt_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=estimate_cost_usd(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_cost_per_million_usd=input_cost_per_million_usd,
            output_cost_per_million_usd=output_cost_per_million_usd,
        ),
        latency_ms=latency_ms,
        retries=retries,
        model_calls=model_calls,
        tool_calls=0,
        validation_outcome=validation_outcome,
        notes=notes,
        model_attempted=model_attempted,
        model_succeeded=model_succeeded,
        model_failed=model_failed,
    )
