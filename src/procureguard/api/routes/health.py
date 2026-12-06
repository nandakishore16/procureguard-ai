"""Health and liveness routes."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from procureguard.api.deps import get_app_settings
from procureguard.config import Settings
from procureguard.schemas.health import HealthResponse

router = APIRouter(tags=["System"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness health check",
    description=(
        "Return non-sensitive service status. This endpoint does not call Gemini, "
        "Langfuse, or any external dependency."
    ),
)
async def health_check(
    settings: Settings = Depends(get_app_settings),
) -> HealthResponse:
    """Return liveness information for the API process."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        gemini_configured=settings.gemini_configured,
        timestamp=datetime.now(UTC),
    )
