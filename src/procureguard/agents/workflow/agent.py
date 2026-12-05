"""Deterministic workflow agent entry point."""

from __future__ import annotations

from procureguard.config import Settings
from procureguard.schemas.envelope import AgentRequest, AgentResult
from procureguard.services.workflow import run_workflow


def run(request: AgentRequest, *, settings: Settings | None = None) -> AgentResult:
    """Independently callable workflow function."""
    return run_workflow(
        request.pack,
        run_id=request.run_id,
        parameters=request.parameters,
        settings=settings,
    )
