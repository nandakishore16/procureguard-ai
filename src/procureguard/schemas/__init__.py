"""Shared API and agent schemas.

Phase 2 will add the cross-agent request/result, evidence, confidence, escalation,
error, and telemetry contracts here. Only the health response is defined in Phase 1.
"""

from procureguard.schemas.health import HealthResponse

__all__ = ["HealthResponse"]
