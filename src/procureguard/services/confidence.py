"""Deterministic confidence calculation and stable finding/escalation helpers."""

from __future__ import annotations

import re

from procureguard.schemas.common import FindingStatus, Severity
from procureguard.schemas.confidence import (
    Confidence,
    ConfidenceComponents,
    compute_score,
    model_signal_to_extraction_confidence,
)
from procureguard.schemas.findings import Escalation, EscalationCode, Finding

_SLUG = re.compile(r"[^a-z0-9]+")


def slug(value: str) -> str:
    """Return a stable lowercase identifier fragment."""
    return _SLUG.sub("-", value.strip().casefold()).strip("-") or "item"


def build_confidence(
    *,
    source_completeness: float,
    extraction_quality: float,
    rule_coverage: float,
    cross_source_consistency: float,
    model_signal: float | None = None,
) -> Confidence:
    """Compute confidence from deterministic components and an optional model signal."""
    extraction = model_signal_to_extraction_confidence(model_signal, extraction_quality)
    components = ConfidenceComponents(
        source_completeness=min(max(source_completeness, 0.0), 1.0),
        extraction_confidence=extraction,
        rule_coverage=min(max(rule_coverage, 0.0), 1.0),
        cross_source_consistency=min(max(cross_source_consistency, 0.0), 1.0),
    )
    score = compute_score(components)
    rationale = (
        "Weighted evidence score: "
        f"source_completeness={components.source_completeness:.3f} (0.30), "
        f"extraction_confidence={components.extraction_confidence:.3f} (0.25), "
        f"rule_coverage={components.rule_coverage:.3f} (0.25), "
        f"cross_source_consistency={components.cross_source_consistency:.3f} (0.20)."
    )
    return Confidence(score=score, components=components, rationale=rationale)


def make_finding(
    *,
    agent: str,
    key: str,
    category: str,
    status: FindingStatus,
    statement: str,
    evidence_ids: list[str],
    confidence: Confidence,
    assumptions: list[str] | None = None,
    limitations: list[str] | None = None,
    subject_id: str | None = None,
) -> Finding:
    """Build a finding with a deterministic ID."""
    return Finding(
        finding_id=f"f:{agent}:{slug(key)}",
        category=category,
        status=status,
        statement=statement,
        evidence_ids=evidence_ids,
        confidence=confidence,
        assumptions=assumptions or [],
        limitations=limitations or [],
        subject_id=subject_id,
    )


def make_escalation(
    *,
    code: EscalationCode,
    subject: str,
    message: str,
    severity: Severity = Severity.HIGH,
    missing_evidence: list[str] | None = None,
    suggested_owner: str = "procurement_reviewer",
    blocking: bool = True,
    evidence_ids: list[str] | None = None,
) -> Escalation:
    """Build an escalation with a deterministic ID."""
    return Escalation(
        escalation_id=f"e:{code.value}:{slug(subject)}",
        code=code,
        severity=severity,
        message=message,
        missing_evidence=missing_evidence or [],
        suggested_owner=suggested_owner,
        blocking=blocking,
        subject_id=subject,
        evidence_ids=evidence_ids or [],
    )


def finding_confidence(
    *,
    supported_checks: int,
    total_checks: int,
    extraction_quality: float = 1.0,
    consistency_issues: int = 0,
    model_signal: float | None = None,
) -> Confidence:
    """Build confidence from observed check coverage and evidence consistency."""
    total = max(total_checks, 1)
    coverage = min(max(supported_checks / total, 0.0), 1.0)
    consistency = max(0.0, 1.0 - 0.25 * max(consistency_issues, 0))
    return build_confidence(
        source_completeness=coverage,
        extraction_quality=extraction_quality,
        rule_coverage=coverage,
        cross_source_consistency=consistency,
        model_signal=model_signal,
    )
