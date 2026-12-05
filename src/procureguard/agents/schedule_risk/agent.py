"""Schedule and Delivery Risk Agent entry point."""

from __future__ import annotations

from procureguard.agents.base import result_from_outcome
from procureguard.config import Settings
from procureguard.schemas.common import AgentName, utc_now
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.schedule_risk import evaluate_schedule_risk

AGENT_VERSION = "0.1.0"


class ScheduleRiskAgent:
    """Compare committed deliveries with required dates and dependencies."""

    name = AgentName.SCHEDULE_RISK
    version = AGENT_VERSION

    def run(self, request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
        """Run deterministic schedule and delivery-risk checks."""
        started_at = utc_now()
        outcome = evaluate_schedule_risk(request.pack)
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
    """Independently callable Schedule Risk function."""
    return ScheduleRiskAgent().run(request, settings=settings)
