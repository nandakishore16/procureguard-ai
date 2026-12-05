"""Health endpoint smoke test."""

from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient

from procureguard.config import get_settings
from procureguard.main import app


def test_health_endpoint_returns_service_status() -> None:
    """The liveness endpoint returns safe service metadata without a Gemini key."""
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200

    body = response.json()
    settings = get_settings()

    assert body["status"] == "ok"
    assert body["service"] == settings.app_name
    assert body["version"] == settings.app_version
    assert body["environment"] == settings.environment
    assert body["gemini_configured"] is settings.gemini_configured
    assert set(body) == {
        "status",
        "service",
        "version",
        "environment",
        "gemini_configured",
        "timestamp",
    }

    parsed_timestamp = datetime.fromisoformat(body["timestamp"].replace("Z", "+00:00"))
    assert parsed_timestamp.tzinfo is not None

    # The health payload must never expose credential material.
    assert "api_key" not in response.text.lower()
    assert "secret" not in response.text.lower()
