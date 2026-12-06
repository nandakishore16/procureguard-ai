"""Advisory human review decision routes.

These endpoints record an internal reviewer decision. They never approve a purchase
order, award a contract, or trigger any external procurement action.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from procureguard.api.deps import get_repository
from procureguard.api.routes.runs import _require_run
from procureguard.persistence.repository import ProcurementRepository
from procureguard.schemas.api import (
    HumanReviewListResponse,
    HumanReviewRecord,
    HumanReviewRequest,
)

router = APIRouter(prefix="/api/v1/runs", tags=["Human Review"])


@router.post(
    "/{run_id}/reviews",
    response_model=HumanReviewRecord,
    summary="Record an advisory human review decision",
    description=(
        "Stores an internal review decision for audit and display. The decision is "
        "advisory only and never executes a procurement transaction."
    ),
)
async def record_review(
    run_id: str,
    payload: HumanReviewRequest,
    repository: ProcurementRepository = Depends(get_repository),
) -> HumanReviewRecord:
    """Persist one advisory review decision."""
    _require_run(repository, run_id)
    review = repository.record_human_review(
        run_id,
        decision=payload.decision,
        reviewer=payload.reviewer,
        rationale=payload.rationale,
    )
    return HumanReviewRecord.model_validate(review)


@router.get(
    "/{run_id}/reviews",
    response_model=HumanReviewListResponse,
    summary="List advisory human review decisions",
)
async def list_reviews(
    run_id: str,
    repository: ProcurementRepository = Depends(get_repository),
) -> HumanReviewListResponse:
    """Return advisory review decisions for one run."""
    _require_run(repository, run_id)
    reviews = repository.get_human_reviews(run_id)
    return HumanReviewListResponse(
        run_id=run_id,
        reviews=[HumanReviewRecord.model_validate(review) for review in reviews],
    )
