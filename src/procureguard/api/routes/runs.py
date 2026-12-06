"""Persisted run retrieval routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from procureguard.api.deps import get_repository
from procureguard.core.errors import ErrorCode, RepositoryError
from procureguard.persistence.repository import ProcurementRepository
from procureguard.schemas.api import (
    EscalationListResponse,
    EscalationRecord,
    EventListResponse,
    EventRecord,
    FindingListResponse,
    FindingRecord,
    MetricsResponse,
    RunListResponse,
    RunRecord,
)

router = APIRouter(prefix="/api/v1/runs", tags=["Runs"])


def _require_run(repository: ProcurementRepository, run_id: str) -> dict:
    run = repository.get_run(run_id)
    if run is None:
        raise RepositoryError(
            "run_id was not found",
            details={"run_id": run_id},
            code=ErrorCode.RUN_NOT_FOUND,
        )
    return run


@router.get(
    "",
    response_model=RunListResponse,
    summary="List persisted workflow runs",
)
async def list_runs(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    repository: ProcurementRepository = Depends(get_repository),
) -> RunListResponse:
    """Return newest runs first."""
    runs = repository.list_runs(limit=limit, offset=offset)
    return RunListResponse(runs=[RunRecord.model_validate(run) for run in runs])


@router.get(
    "/{run_id}",
    response_model=RunRecord,
    summary="Get one persisted run",
)
async def get_run(
    run_id: str,
    repository: ProcurementRepository = Depends(get_repository),
) -> RunRecord:
    """Return the validated result envelope and run metadata."""
    return RunRecord.model_validate(_require_run(repository, run_id))


@router.get(
    "/{run_id}/events",
    response_model=EventListResponse,
    summary="Get agent execution events",
)
async def get_run_events(
    run_id: str,
    repository: ProcurementRepository = Depends(get_repository),
) -> EventListResponse:
    """Return agent events in execution order."""
    _require_run(repository, run_id)
    events = repository.get_events(run_id)
    return EventListResponse(
        run_id=run_id,
        events=[EventRecord.model_validate(event) for event in events],
    )


@router.get(
    "/{run_id}/findings",
    response_model=FindingListResponse,
    summary="Get persisted findings",
)
async def get_run_findings(
    run_id: str,
    repository: ProcurementRepository = Depends(get_repository),
) -> FindingListResponse:
    """Return evidence-backed findings for one run."""
    _require_run(repository, run_id)
    findings = repository.get_findings(run_id)
    return FindingListResponse(
        run_id=run_id,
        findings=[FindingRecord.model_validate(finding) for finding in findings],
    )


@router.get(
    "/{run_id}/escalations",
    response_model=EscalationListResponse,
    summary="Get persisted escalations",
)
async def get_run_escalations(
    run_id: str,
    repository: ProcurementRepository = Depends(get_repository),
) -> EscalationListResponse:
    """Return explicit human escalations for one run."""
    _require_run(repository, run_id)
    escalations = repository.get_escalations(run_id)
    return EscalationListResponse(
        run_id=run_id,
        escalations=[EscalationRecord.model_validate(item) for item in escalations],
    )


@router.get(
    "/{run_id}/metrics",
    response_model=MetricsResponse,
    summary="Get measured latency and usage metrics",
)
async def get_run_metrics(
    run_id: str,
    repository: ProcurementRepository = Depends(get_repository),
) -> MetricsResponse:
    """Return measured latency and model usage. Deterministic runs report zero calls."""
    metrics = repository.get_metrics(run_id)
    if metrics is None:
        _require_run(repository, run_id)
    return MetricsResponse.model_validate(metrics)
