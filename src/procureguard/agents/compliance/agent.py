"""Specification and Submittal Compliance Agent entry point."""

from __future__ import annotations

from procureguard.agents.base import result_from_outcome
from procureguard.config import Settings
from procureguard.schemas.common import AgentName, utc_now
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.compliance import evaluate_compliance

AGENT_VERSION = "0.1.0"


class ComplianceAgent:
    """Assess supplier submittals against technical requirements."""

    name = AgentName.COMPLIANCE
    version = AGENT_VERSION

    def run(self, request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
        """Run deterministic compliance checks."""
        started_at = utc_now()
        outcome = evaluate_compliance(request.pack)
        completed_at = utc_now()
        return result_from_outcome(
            request=request,
            agent_name=self.name,
            agent_version=self.version,
            outcome=outcome,
            started_at=started_at,
            completed_at=completed_at,
            settings=settings,
        )


def run(request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
    """Independently callable Compliance function."""
    return ComplianceAgent().run(request, settings=settings)
