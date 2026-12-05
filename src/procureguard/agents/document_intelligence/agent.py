"""Document Intelligence Agent entry point."""

from __future__ import annotations

from procureguard.agents.base import result_from_outcome
from procureguard.config import Settings
from procureguard.schemas.common import AgentName, utc_now
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.document_intelligence import extract_documents
from procureguard.services.gemini import StructuredExtractor

AGENT_VERSION = "0.1.0"


class DocumentIntelligenceAgent:
    """Extract and normalize procurement facts with page-level evidence."""

    name = AgentName.DOCUMENT_INTELLIGENCE
    version = AGENT_VERSION

    def run(
        self,
        request: AgentRequest,
        *,
        use_model: bool | None = None,
        extractor: StructuredExtractor | None = None,
        settings: Settings | None = None,
    ) -> AgentResult:
        """Run document extraction for a validated request."""
        requested = (
            bool(request.parameters.get("use_model", False)) if use_model is None else use_model
        )
        started_at = utc_now()
        outcome = extract_documents(
            request.pack,
            use_model=requested,
            extractor=extractor,
            settings=settings,
        )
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


def run(
    request: AgentRequest,
    *,
    use_model: bool | None = None,
    extractor: StructuredExtractor | None = None,
    settings: Settings | None = None,
) -> AgentResult:
    """Independently callable Document Intelligence function."""
    return DocumentIntelligenceAgent().run(
        request, use_model=use_model, extractor=extractor, settings=settings
    )
