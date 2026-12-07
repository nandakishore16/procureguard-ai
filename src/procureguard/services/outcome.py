"""Internal service outcome container."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from procureguard.schemas.common import AgentStatus
from procureguard.schemas.confidence import Confidence
from procureguard.schemas.findings import Contradiction, Escalation, Finding


@dataclass
class AgentOutcome:
    """Deterministic result of one agent service, before envelope construction."""

    status: AgentStatus
    summary: str
    payload: dict[str, Any]
    findings: list[Finding] = field(default_factory=list)
    escalations: list[Escalation] = field(default_factory=list)
    contradictions: list[Contradiction] = field(default_factory=list)
    confidence: Confidence | None = None
    model_result: Any | None = None
    model_calls: int = 0
    model_attempted: bool = False
    model_succeeded: bool = False
    model_failed: bool = False
