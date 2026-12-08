"""Shared request resolution and agent invocation helpers for API and MCP adapters."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from procureguard.agents.bid_leveling.agent import run as run_bid_leveling
from procureguard.agents.compliance.agent import run as run_compliance
from procureguard.agents.document_intelligence.agent import run as run_document_intelligence
from procureguard.agents.governance.agent import run as run_governance
from procureguard.agents.product_discovery.agent import run as run_product_discovery
from procureguard.agents.schedule_risk.agent import run as run_schedule_risk
from procureguard.config import Settings
from procureguard.core.errors import AgentInputError, ErrorCode
from procureguard.persistence.repository import ProcurementRepository
from procureguard.schemas.common import AgentName
from procureguard.schemas.envelope import AgentResult
from procureguard.schemas.procurement import (
    ProcurementDocument,
    ProcurementPack,
    ProcurementPackInput,
)
from procureguard.services.agent_runtime import build_request
from procureguard.services.dataset import load_dataset_pack
from procureguard.services.evidence import normalize_pack
from procureguard.services.pack_builder import build_pack_from_documents, extraction_issues
from procureguard.services.workflow import run_workflow

_RUNNERS = {
    AgentName.DOCUMENT_INTELLIGENCE: run_document_intelligence,
    AgentName.BID_LEVELING: run_bid_leveling,
    AgentName.COMPLIANCE: run_compliance,
    AgentName.SCHEDULE_RISK: run_schedule_risk,
    AgentName.GOVERNANCE: run_governance,
    AgentName.PRODUCT_DISCOVERY: run_product_discovery,
}

_REQUIRED_FOR_GOVERNANCE = (
    AgentName.BID_LEVELING,
    AgentName.COMPLIANCE,
    AgentName.SCHEDULE_RISK,
)


def new_run_id() -> str:
    """Return a stable-shaped, unique run identifier."""
    return f"run-{uuid4().hex[:16]}"


def resolve_pack(
    pack: ProcurementPackInput | dict[str, Any] | None,
    *,
    dataset_id: str = "dc-electrical-01",
    documents: list[ProcurementDocument] | None = None,
    settings: Settings,
    use_model: bool = False,
) -> ProcurementPack:
    """Resolve a supplied pack, extracted document pack, or bundled dataset.

    Exactly one source is used. A supplied structured ``pack`` takes precedence, then
    supplied ``documents`` are extracted and reconciled into a pack, then a safely
    named bundled dataset is loaded. Supplying both a pack and documents is rejected
    rather than silently preferring one.
    """
    if pack is not None and documents:
        raise AgentInputError(
            "provide either a structured pack or documents, not both",
            details={"pack_id": getattr(pack, "pack_id", None), "document_count": len(documents)},
            code=ErrorCode.AGENT_INPUT_INVALID,
        )
    if pack is not None:
        parsed = ProcurementPackInput.model_validate(pack) if isinstance(pack, dict) else pack
        return normalize_pack(parsed)
    if documents is not None:
        if len({document.document_id for document in documents}) != len(documents):
            raise AgentInputError("supplied documents must have unique document IDs")
        return build_pack_from_documents(
            documents,
            pack_id=f"pack-documents-{uuid4().hex[:8]}",
            title="Extracted procurement document pack",
            use_model=use_model,
            settings=settings,
        ).pack
    return load_dataset_pack(dataset_id, root=settings.datasets_dir)


def invoke_agent(
    agent_name: AgentName,
    *,
    pack: ProcurementPack,
    settings: Settings,
    run_id: str,
    parameters: dict[str, Any] | None = None,
    specialist_results: list[AgentResult] | None = None,
    repository: ProcurementRepository | None = None,
) -> AgentResult:
    """Invoke one specialist, the workflow, or governance with dependencies."""
    params = parameters or {}
    if agent_name == AgentName.WORKFLOW:
        return run_workflow(
            pack,
            run_id=run_id,
            parameters=params,
            settings=settings,
            repository=repository,
        )
    if agent_name != AgentName.DOCUMENT_INTELLIGENCE:
        blocking = [issue for issue in extraction_issues(pack) if issue.blocking]
        if blocking:
            raise AgentInputError(
                "document extraction requires human resolution before specialist analysis",
                details={"issues": [issue.model_dump(mode="json") for issue in blocking]},
            )
    if agent_name not in _RUNNERS:
        raise AgentInputError(
            "unsupported agent name",
            details={"agent_name": agent_name.value, "supported": sorted(_RUNNERS)},
            code=ErrorCode.AGENT_INPUT_INVALID,
        )
    if agent_name == AgentName.GOVERNANCE and not specialist_results:
        specialist_results = [
            invoke_agent(
                required,
                pack=pack,
                settings=settings,
                run_id=run_id,
                parameters=params,
                repository=repository,
            )
            for required in _REQUIRED_FOR_GOVERNANCE
        ]
    request = build_request(
        agent_name=agent_name,
        pack=pack,
        run_id=run_id,
        parameters=params,
        specialist_results=specialist_results or [],
    )
    runner = _RUNNERS[agent_name]
    if agent_name == AgentName.DOCUMENT_INTELLIGENCE:
        result = runner(
            request,
            use_model=bool(params.get("use_model", False)),
            settings=settings,
        )
    else:
        result = runner(request, settings=settings)
    if repository is not None:
        repository.save_agent_result(result)
    return result
