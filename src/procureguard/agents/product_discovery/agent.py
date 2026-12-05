"""Product Discovery Agent entry point (secondary priority)."""

from __future__ import annotations

from procureguard.agents.base import result_from_outcome
from procureguard.config import Settings
from procureguard.schemas.common import AgentName, utc_now
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.product_discovery import discover_products

AGENT_VERSION = "0.1.0"


class ProductDiscoveryAgent:
    """Search a supplied catalog only; never fabricate product identifiers."""

    name = AgentName.PRODUCT_DISCOVERY
    version = AGENT_VERSION

    def run(self, request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
        """Run catalog search using request parameters."""
        started_at = utc_now()
        outcome = discover_products(request.pack, parameters=request.parameters)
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
    """Independently callable Product Discovery function."""
    return ProductDiscoveryAgent().run(request, settings=settings)
