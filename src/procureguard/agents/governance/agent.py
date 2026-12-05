"""Procurement Governance and Reviewer Agent entry point."""

from __future__ import annotations

from procureguard.agents.base import result_from_outcome
from procureguard.config import Settings, get_settings
from procureguard.schemas.common import AgentName, utc_now
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.governance import review_governance

AGENT_VERSION = "0.1.0"


class GovernanceAgent:
    """Validate specialist findings and recommend a supplier for human review."""

    name = AgentName.GOVERNANCE
    version = AGENT_VERSION

    def run(self, request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
        """Run governance checks over specialist result envelopes."""
        resolved = settings or get_settings()
        started_at = utc_now()
        outcome = review_governance(
            request.pack,
            request.specialist_results,
            evidence_min_confidence=resolved.evidence_min_confidence,
        )
        completed_at = utc_now()
        return result_from_outcome(
            request=request,
            agent_name=self.name,
            agent_version=self.version,
            outcome=outcome,
            started_at=started_at,
            completed_at=completed_at,
            settings=resolved,
        )


def run(request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
    """Independently callable Governance function."""
    return GovernanceAgent().run(request, settings=settings)
