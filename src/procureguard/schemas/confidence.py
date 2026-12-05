"""Deterministic confidence contracts.

Confidence is computed from evidence components by Python. A model-provided score
is only an extraction-quality signal and is capped by the deterministic quality
measure before it enters the weighted calculation.
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from procureguard.schemas.common import StrictModel


class ConfidenceComponents(StrictModel):
    """Inputs to the deterministic confidence calculation, each in ``[0, 1]``."""

    source_completeness: float = Field(ge=0.0, le=1.0)
    extraction_confidence: float = Field(ge=0.0, le=1.0)
    rule_coverage: float = Field(ge=0.0, le=1.0)
    cross_source_consistency: float = Field(ge=0.0, le=1.0)


class Confidence(StrictModel):
    """Evidence-derived confidence with a reproducible method identifier."""

    score: float = Field(ge=0.0, le=1.0)
    method: str = Field(default="weighted_evidence_v1", min_length=1)
    method_version: str = Field(default="1.0.0", min_length=1)
    components: ConfidenceComponents
    rationale: str = Field(min_length=1)

    @model_validator(mode="after")
    def _score_matches_components(self) -> Self:
        expected = compute_score(self.components)
        if abs(self.score - expected) > 1e-9:
            raise ValueError("confidence score does not match deterministic components")
        return self

    def is_below(self, threshold: float) -> bool:
        """Return whether the score is below a configured policy threshold."""
        return self.score < threshold


WEIGHTS: dict[str, float] = {
    "source_completeness": 0.30,
    "extraction_confidence": 0.25,
    "rule_coverage": 0.25,
    "cross_source_consistency": 0.20,
}
"""Documented confidence weights. They sum to 1.0 and are unit-tested."""


def compute_score(components: ConfidenceComponents) -> float:
    """Compute the weighted confidence score deterministically."""
    score = (
        WEIGHTS["source_completeness"] * components.source_completeness
        + WEIGHTS["extraction_confidence"] * components.extraction_confidence
        + WEIGHTS["rule_coverage"] * components.rule_coverage
        + WEIGHTS["cross_source_consistency"] * components.cross_source_consistency
    )
    return round(min(max(score, 0.0), 1.0), 6)


def model_signal_to_extraction_confidence(
    signal: float | None, deterministic_quality: float
) -> float:
    """Convert an optional model score into a bounded extraction component.

    The model cannot raise confidence above the deterministic extraction quality.
    A missing or invalid model signal simply uses the deterministic quality.
    """
    quality = min(max(deterministic_quality, 0.0), 1.0)
    if signal is None:
        return quality
    try:
        bounded = min(max(float(signal), 0.0), 1.0)
    except (TypeError, ValueError):
        return quality
    return round(min(bounded, quality), 6)
