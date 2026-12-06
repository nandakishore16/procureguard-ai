"""FastAPI dependencies for settings and the persistence repository."""

from __future__ import annotations

from fastapi import Request

from procureguard.config import Settings
from procureguard.persistence.repository import ProcurementRepository


def get_app_settings(request: Request) -> Settings:
    """Return the settings bound to the running application."""
    return request.app.state.settings


def get_repository(request: Request) -> ProcurementRepository:
    """Return the persistence repository bound to the running application."""
    return request.app.state.repository
