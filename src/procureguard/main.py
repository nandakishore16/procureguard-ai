"""FastAPI application factory for ProcureGuard AI."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from procureguard.api.errors import register_exception_handlers
from procureguard.api.routes.assessment import router as assessment_router
from procureguard.api.routes.datasets import router as datasets_router
from procureguard.api.routes.documents import router as documents_router
from procureguard.api.routes.health import router as health_router
from procureguard.api.routes.reviews import router as reviews_router
from procureguard.api.routes.runs import router as runs_router
from procureguard.config import Settings, get_settings
from procureguard.core.logging import configure_logging
from procureguard.persistence.repository import (
    ProcurementRepository,
    SqliteProcurementRepository,
)

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    repository: ProcurementRepository | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application.

    Args:
        settings: Optional settings override, useful for tests and embedding.
            Defaults to the process-wide cached settings.
        repository: Optional persistence repository. Defaults to a SQLite
            repository configured from ``DATABASE_URL``/``SQLITE_PATH``.

    Returns:
        A configured FastAPI application.
    """
    resolved = settings or get_settings()
    configure_logging(resolved.log_level)
    resolved_repository = repository or SqliteProcurementRepository.from_url(
        resolved.resolved_database_url,
        busy_timeout_ms=resolved.database_busy_timeout_ms,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        resolved.ensure_local_directories()
        resolved_repository.initialize()
        logger.info(
            "Starting %s v%s (environment=%s, gemini_configured=%s)",
            resolved.app_name,
            resolved.app_version,
            resolved.environment,
            resolved.gemini_configured,
        )
        yield
        logger.info("Stopping %s v%s", resolved.app_name, resolved.app_version)

    docs_enabled = resolved.environment != "production"
    app = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        description=(
            "Evidence-backed multi-agent construction procurement intelligence. "
            "Read-only decision support; no real procurement transactions."
        ),
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )
    app.state.settings = resolved
    app.state.repository = resolved_repository
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(datasets_router)
    app.include_router(assessment_router)
    app.include_router(runs_router)
    app.include_router(reviews_router)
    app.include_router(documents_router)

    @app.get("/", include_in_schema=False)
    async def service_root() -> dict[str, str]:
        """Return minimal service discovery information."""
        body = {
            "service": resolved.app_name,
            "version": resolved.app_version,
            "health": "/health",
        }
        if docs_enabled:
            body["docs"] = "/docs"
        return body

    return app


app = create_app()
