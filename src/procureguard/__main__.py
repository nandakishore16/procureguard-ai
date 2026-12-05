"""Module entry point for ``python -m procureguard``."""

from __future__ import annotations

import uvicorn

from procureguard.config import get_settings


def main() -> None:
    """Run the FastAPI application with settings from the environment."""
    settings = get_settings()
    uvicorn.run(
        "procureguard.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
