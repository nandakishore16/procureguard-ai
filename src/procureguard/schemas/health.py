"""Health-check response contract."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from procureguard.config import EnvironmentName


class HealthResponse(BaseModel):
    """Non-sensitive liveness response for the FastAPI service."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = Field(default="ok", description="Liveness status.")
    service: str = Field(description="Configured service name.")
    version: str = Field(description="Application version.")
    environment: EnvironmentName = Field(description="Deployment environment.")
    gemini_configured: bool = Field(
        description="Whether a non-empty Gemini API key is configured. The key is never returned."
    )
    timestamp: datetime = Field(description="UTC timestamp when the response was generated.")
