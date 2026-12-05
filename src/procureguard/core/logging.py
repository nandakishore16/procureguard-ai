"""Process-wide logging setup.

Logging is intentionally plain standard-library logging for the MVP. Structured
telemetry (tokens, cost, latency) will be handled by the observability layer in a
later phase. Never log secrets or full document contents here.
"""

from __future__ import annotations

import logging

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once and set the application logger level."""
    resolved = logging.getLevelNamesMapping().get(level.upper())
    if resolved is None:
        raise ValueError(f"Unsupported log level: {level!r}")

    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=resolved,
            format=_LOG_FORMAT,
            datefmt=_DATE_FORMAT,
        )

    logging.getLogger("procureguard").setLevel(resolved)
