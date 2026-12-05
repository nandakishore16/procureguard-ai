"""Bid Leveling Agent entry point."""

from __future__ import annotations

from procureguard.agents.base import result_from_outcome
from procureguard.config import Settings
from procureguard.schemas.common import AgentName, utc_now
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.bid_leveling import evaluate_bids

AGENT_VERSION = "0.1.0"


class BidLevelingAgent:
    """Normalize quotations and rank bids with Decimal arithmetic."""

    name = AgentName.BID_LEVELING
    version = AGENT_VERSION

    def run(self, request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
        """Run deterministic bid leveling."""
        started_at = utc_now()
        outcome = evaluate_bids(request.pack)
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
    """Independently callable Bid Leveling function."""
    return BidLevelingAgent().run(request, settings=settings)
