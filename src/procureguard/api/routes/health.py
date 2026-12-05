"""Health and liveness routes."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter

from procureguard.config import get_settings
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
async def health_check() -> HealthResponse:
    """Return liveness information for the API process."""
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        gemini_configured=settings.gemini_configured,
        timestamp=datetime.now(UTC),
    )
