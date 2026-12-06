"""Central environment-backed configuration.

All runtime configuration must flow through :class:`Settings`. Do not read
environment variables directly in feature modules. Secrets are stored as
``SecretStr`` and must never be logged or serialized into API responses.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from procureguard import __version__

EnvironmentName = Literal["development", "test", "staging", "production"]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and ``.env``.

    The application must start without model credentials. Gemini and Langfuse
    credentials are optional at this layer; feature code is responsible for
    failing clearly when a configured capability is actually required.
    """

    model_config = SettingsConfigDict(
        env_file=(".env",),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        validate_default=True,
    )

    # Application
    app_name: str = Field(default="ProcureGuard AI", min_length=1)
    app_version: str = Field(default=__version__, min_length=1)
    environment: EnvironmentName = "development"
    debug: bool = False
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    api_prefix: str = "/api/v1"

    # Gemini (google-genai). A blank value means "not configured".
    gemini_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    )
    gemini_model: str = Field(default="gemini-2.5-flash", min_length=1)
    gemini_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    gemini_max_output_tokens: int = Field(default=4096, ge=1)
    gemini_timeout_seconds: float = Field(default=60.0, gt=0.0)

    # Explicit provider pricing used for telemetry cost estimates. Defaults are
    # zero so the application never invents a price; set from your own price sheet.
    gemini_input_cost_per_million_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    gemini_output_cost_per_million_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))

    # Langfuse observability (optional).
    langfuse_enabled: bool = False
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    # Local storage and limits. ``DATABASE_URL`` is the primary switch; when it is
    # blank the SQLite path below is used. Only SQLite is provisioned for the MVP.
    database_url: str = ""
    database_busy_timeout_ms: int = Field(default=5000, ge=100, le=60000)
    sqlite_path: Path = Path("data/procureguard.db")
    datasets_dir: Path = Path("datasets/synthetic")
    artifacts_dir: Path = Path("artifacts")
    max_upload_mb: int = Field(default=25, ge=1, le=200)

    # Evidence and human-in-the-loop policy thresholds.
    evidence_min_confidence: float = Field(default=0.60, ge=0.0, le=1.0)
    human_review_confidence_threshold: float = Field(default=0.70, ge=0.0, le=1.0)

    @field_validator(
        "gemini_api_key",
        "langfuse_public_key",
        "langfuse_secret_key",
        mode="before",
    )
    @classmethod
    def _blank_secret_to_none(cls, value: object) -> object:
        """Treat empty environment values as unconfigured, not as credentials."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        normalised = value.strip().upper()
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}
        if normalised not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return normalised

    @property
    def resolved_database_url(self) -> str:
        """Return the configured database URL or a SQLite default."""
        configured = self.database_url.strip()
        if configured:
            return configured
        return f"sqlite:///{self.sqlite_path.as_posix()}"

    @property
    def gemini_configured(self) -> bool:
        """Return whether a non-empty Gemini API key is configured."""
        return bool(
            self.gemini_api_key is not None and self.gemini_api_key.get_secret_value().strip()
        )

    @property
    def langfuse_configured(self) -> bool:
        """Return whether Langfuse is enabled with both required credentials."""
        public_key = (self.langfuse_public_key or "").strip()
        secret_key = (
            self.langfuse_secret_key.get_secret_value().strip()
            if self.langfuse_secret_key is not None
            else ""
        )
        return self.langfuse_enabled and bool(public_key) and bool(secret_key)

    def ensure_local_directories(self) -> None:
        """Create local directories required by the application on startup."""
        for directory in (
            self.sqlite_path.parent,
            self.datasets_dir,
            self.artifacts_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide cached settings instance."""
    return Settings()
