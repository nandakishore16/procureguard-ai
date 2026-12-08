"""Full assessment and independent agent invocation routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from procureguard.api.deps import get_app_settings, get_repository
from procureguard.config import Settings
from procureguard.core.errors import AgentInputError, ErrorCode
from procureguard.persistence.repository import ProcurementRepository
from procureguard.schemas.api import AgentInvocationRequest, AssessmentRequest
from procureguard.schemas.common import AgentName
from procureguard.schemas.envelope import AgentResult
from procureguard.services.invocation import invoke_agent, new_run_id, resolve_pack

router = APIRouter(prefix="/api/v1", tags=["Analysis"])


@router.post(
    "/assessment",
    response_model=AgentResult,
    summary="Run the full read-only procurement assessment",
    description=(
        "Runs the LangGraph assessment: document extraction, bid leveling, compliance, "
        "schedule risk, optional product discovery, and governance review. The result "
        "is advisory decision support and always requires a human decision."
    ),
)
async def create_assessment(
    payload: AssessmentRequest,
    settings: Settings = Depends(get_app_settings),
    repository: ProcurementRepository = Depends(get_repository),
) -> AgentResult:
    """Run and persist a complete assessment."""
    pack = resolve_pack(
        payload.pack,
        dataset_id=payload.dataset_id,
        documents=payload.documents,
        settings=settings,
        use_model=payload.parameters.get("use_model") is True,
    )
    return invoke_agent(
        AgentName.WORKFLOW,
        pack=pack,
        settings=settings,
        run_id=payload.run_id or new_run_id(),
        parameters=payload.parameters,
        repository=repository,
    )


@router.post(
    "/agents/{agent_name}",
    response_model=AgentResult,
    summary="Invoke one specialist agent independently",
    description=(
        "Each specialist is callable without running the full workflow. Governance "
        "runs its required specialist dependencies when they are not supplied."
    ),
)
async def invoke_specialist(
    agent_name: AgentName,
    payload: AgentInvocationRequest,
    settings: Settings = Depends(get_app_settings),
    repository: ProcurementRepository = Depends(get_repository),
) -> AgentResult:
    """Invoke one specialist and persist its validated envelope."""
    if payload.specialist_results and agent_name != AgentName.GOVERNANCE:
        raise AgentInputError(
            "specialist_results are only accepted by the governance agent",
            details={"agent_name": agent_name.value},
            code=ErrorCode.AGENT_INPUT_INVALID,
        )
    pack = resolve_pack(
        payload.pack,
        dataset_id=payload.dataset_id,
        documents=payload.documents,
        settings=settings,
        use_model=payload.parameters.get("use_model") is True,
    )
    return invoke_agent(
        agent_name,
        pack=pack,
        settings=settings,
        run_id=payload.run_id or new_run_id(),
        parameters=payload.parameters,
        specialist_results=payload.specialist_results,
        repository=repository,
    )
