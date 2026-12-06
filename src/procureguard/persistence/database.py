"""Lightweight SQLite connection management for the MVP persistence layer.

The database URL is environment-driven through ``DATABASE_URL``. Only SQLite is
provisioned for the hackathon. The schema uses portable SQL types so a future
PostgreSQL repository can implement the same interface with minimal changes.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from procureguard.config import Settings
from procureguard.core.errors import RepositoryError, UnsupportedDatabaseError

_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    pack_id TEXT,
    synthetic INTEGER NOT NULL DEFAULT 1,
    agent_name TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    recommendation TEXT,
    recommended_supplier_id TEXT,
    confidence_score REAL,
    started_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    latency_ms REAL NOT NULL DEFAULT 0,
    model_calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost_usd TEXT,
    schema_version TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    latency_ms REAL NOT NULL DEFAULT 0,
    model TEXT,
    prompt_version TEXT,
    model_calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost_usd TEXT,
    findings_count INTEGER NOT NULL DEFAULT 0,
    escalations_count INTEGER NOT NULL DEFAULT 0,
    contradictions_count INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES workflow_runs (run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS findings (
    run_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL,
    statement TEXT NOT NULL,
    evidence_ids_json TEXT NOT NULL,
    confidence_score REAL NOT NULL,
    subject_id TEXT,
    assumptions_json TEXT NOT NULL,
    limitations_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, finding_id),
    FOREIGN KEY (run_id) REFERENCES workflow_runs (run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS escalations (
    run_id TEXT NOT NULL,
    escalation_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    missing_evidence_json TEXT NOT NULL,
    suggested_owner TEXT NOT NULL,
    blocking INTEGER NOT NULL,
    subject_id TEXT,
    evidence_ids_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, escalation_id),
    FOREIGN KEY (run_id) REFERENCES workflow_runs (run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS human_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    rationale TEXT NOT NULL,
    advisory INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES workflow_runs (run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_agent_events_run_id ON agent_events (run_id);
CREATE INDEX IF NOT EXISTS idx_findings_run_id ON findings (run_id);
CREATE INDEX IF NOT EXISTS idx_escalations_run_id ON escalations (run_id);
CREATE INDEX IF NOT EXISTS idx_human_reviews_run_id ON human_reviews (run_id);
"""


def parse_sqlite_url(url: str) -> Path:
    """Convert a ``sqlite:///`` URL to a local path.

    Supports relative paths, absolute POSIX paths, Windows drive paths, and
    ``:memory:``. Other database backends raise a clear configuration error instead
    of silently falling back.
    """
    normalized = url.strip()
    if not normalized:
        raise RepositoryError("DATABASE_URL is empty and no SQLite fallback was configured")
    if normalized.startswith("sqlite://"):
        remainder = normalized[len("sqlite://") :]
        if remainder.startswith("/"):
            remainder = remainder[1:]
        if not remainder:
            raise RepositoryError("SQLite DATABASE_URL must include a database path")
        return Path(remainder)
    scheme = normalized.split(":", 1)[0].lower()
    raise UnsupportedDatabaseError(
        f"database backend {scheme!r} is not provisioned for this MVP; use sqlite:///",
        details={"supported_schemes": ["sqlite"]},
    )


class Database:
    """Open short-lived SQLite connections with WAL and busy-timeout settings."""

    def __init__(self, url: str, *, busy_timeout_ms: int = 5000) -> None:
        self.url = url
        self.path = parse_sqlite_url(url)
        self.busy_timeout_ms = busy_timeout_ms
        self._memory_connection: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls, settings: Settings) -> Database:
        """Build a database from central configuration."""
        return cls(
            settings.resolved_database_url,
            busy_timeout_ms=settings.database_busy_timeout_ms,
        )

    @property
    def is_memory(self) -> bool:
        """Return whether the database is an in-memory test database."""
        return str(self.path) == ":memory:"

    def initialize(self) -> None:
        """Create the schema if it does not exist."""
        if not self.is_memory:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(_SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection inside a short transaction.

        Every connection enables WAL (when supported), a busy timeout, foreign
        keys, and normal synchronous durability. Callers must keep transactions
        short; each repository method opens and closes its own connection.

        SQLite ``:memory:`` databases are private per connection, so a single
        shared connection is reused for that mode. Production uses file-backed
        SQLite (or a future server backend), where each call opens its own short
        connection.
        """
        if self.is_memory:
            with self._lock:
                connection = self._memory_connection
                if connection is None:
                    connection = self._new_connection()
                    self._memory_connection = connection
                try:
                    yield connection
                    connection.commit()
                except sqlite3.Error as exc:
                    connection.rollback()
                    raise RepositoryError(
                        "database operation failed",
                        details={"backend": "sqlite", "reason": type(exc).__name__},
                    ) from exc
                except Exception:
                    connection.rollback()
                    raise
            return

        connection = self._new_connection()
        try:
            yield connection
            connection.commit()
        except sqlite3.Error as exc:
            connection.rollback()
            raise RepositoryError(
                "database operation failed",
                details={"backend": "sqlite", "reason": type(exc).__name__},
            ) from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _new_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.path,
            timeout=max(self.busy_timeout_ms / 1000.0, 0.1),
            check_same_thread=not self.is_memory,
        )
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
        connection.execute("PRAGMA foreign_keys = ON")
        if not self.is_memory:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
        return connection
