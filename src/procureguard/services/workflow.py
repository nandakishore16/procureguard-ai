"""Deterministic end-to-end orchestration of the specialist agents.

The public ``run_workflow`` entry point delegates to the LangGraph StateGraph in
:mod:`procureguard.services.orchestration`. Each specialist remains independently
callable and does not depend on this module.
"""

from __future__ import annotations

from typing import Any

from procureguard.config import Settings
from procureguard.persistence.repository import ProcurementRepository
from procureguard.schemas.envelope import AgentResult
from procureguard.schemas.procurement import ProcurementPack
from procureguard.services.orchestration import run_graph_workflow


def run_workflow(
    pack: ProcurementPack,
    *,
    run_id: str,
    parameters: dict[str, Any] | None = None,
    settings: Settings | None = None,
    repository: ProcurementRepository | None = None,
) -> AgentResult:
    """Run the LangGraph Document Intelligence, specialist, and governance sequence."""
    return run_graph_workflow(
        pack,
        run_id=run_id,
        parameters=parameters,
        settings=settings,
        repository=repository,
    )
