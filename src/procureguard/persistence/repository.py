"""Repository abstraction over workflow, event, finding, and review persistence.

Business logic depends on :class:`ProcurementRepository`, not on SQLite SQL. The
SQLite implementation is the only provisioned backend for the hackathon; a future
PostgreSQL implementation can satisfy the same protocol.
"""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from typing import Any, Protocol

from procureguard.core.errors import ErrorCode, RepositoryError
from procureguard.persistence.database import Database
from procureguard.schemas.common import utc_now
from procureguard.schemas.envelope import AgentResult


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _now_iso() -> str:
    return utc_now().isoformat()


class ProcurementRepository(Protocol):
    """Backend-agnostic persistence interface used by API and MCP adapters."""

    def initialize(self) -> None: ...

    def save_agent_result(self, result: AgentResult) -> None: ...

    def save_workflow_result(
        self, result: AgentResult, specialist_results: list[AgentResult]
    ) -> None: ...

    def list_runs(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]: ...

    def get_run(self, run_id: str) -> dict[str, Any] | None: ...

    def get_events(self, run_id: str) -> list[dict[str, Any]]: ...

    def get_findings(self, run_id: str) -> list[dict[str, Any]]: ...

    def get_escalations(self, run_id: str) -> list[dict[str, Any]]: ...

    def get_metrics(self, run_id: str) -> dict[str, Any] | None: ...

    def record_human_review(
        self, run_id: str, *, decision: str, reviewer: str, rationale: str
    ) -> dict[str, Any]: ...

    def get_human_reviews(self, run_id: str) -> list[dict[str, Any]]: ...


class SqliteProcurementRepository:
    """SQLite implementation with short transactions and WAL mode."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._initialized = False

    @classmethod
    def from_url(cls, url: str, *, busy_timeout_ms: int = 5000) -> SqliteProcurementRepository:
        """Build a repository directly from a database URL."""
        return cls(Database(url, busy_timeout_ms=busy_timeout_ms))

    def initialize(self) -> None:
        """Create the schema once per process."""
        if not self._initialized:
            self.database.initialize()
            self._initialized = True

    # ------------------------------------------------------------------ writes

    def save_agent_result(self, result: AgentResult) -> None:
        """Persist one agent invocation without overwriting workflow metadata."""
        self.initialize()
        with self.database.connect() as connection:
            self._upsert_run(connection, result)
            self._insert_event(connection, result)

    def save_workflow_result(
        self, result: AgentResult, specialist_results: list[AgentResult]
    ) -> None:
        """Persist a complete assessment, its events, findings, and escalations."""
        self.initialize()
        all_results = [*specialist_results, result]
        with self.database.connect() as connection:
            self._upsert_run(connection, result)
            connection.execute("DELETE FROM agent_events WHERE run_id = ?", (result.run_id,))
            for item in all_results:
                self._insert_event(connection, item)
                self._insert_findings(connection, item)
                self._insert_escalations(connection, item)

    def record_human_review(
        self, run_id: str, *, decision: str, reviewer: str, rationale: str
    ) -> dict[str, Any]:
        """Record an internal advisory human decision. Never executes procurement."""
        self.initialize()
        with self.database.connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM workflow_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if exists is None:
                raise RepositoryError(
                    "run_id is not present in persistence",
                    details={"run_id": run_id},
                    code=ErrorCode.RUN_NOT_FOUND,
                )
            created_at = _now_iso()
            cursor = connection.execute(
                """
                INSERT INTO human_reviews
                    (run_id, decision, reviewer, rationale, advisory, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (run_id, decision, reviewer, rationale, created_at),
            )
            review_id = int(cursor.lastrowid or 0)
        return {
            "review_id": review_id,
            "run_id": run_id,
            "decision": decision,
            "reviewer": reviewer,
            "rationale": rationale,
            "advisory": True,
            "created_at": created_at,
        }

    # ------------------------------------------------------------------- reads

    def list_runs(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """Return newest workflow runs first."""
        self.initialize()
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM workflow_runs
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (max(1, min(limit, 500)), max(0, offset)),
            ).fetchall()
        return [self._run_row(row) for row in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """Return one run summary plus its validated result envelope."""
        self.initialize()
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        return self._run_row(row) if row is not None else None

    def get_events(self, run_id: str) -> list[dict[str, Any]]:
        """Return agent execution events for one run in execution order."""
        self.initialize()
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_events WHERE run_id = ? ORDER BY event_id",
                (run_id,),
            ).fetchall()
        return [self._event_row(row) for row in rows]

    def get_findings(self, run_id: str) -> list[dict[str, Any]]:
        """Return persisted findings for one run."""
        self.initialize()
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM findings WHERE run_id = ? ORDER BY finding_id", (run_id,)
            ).fetchall()
        return [self._finding_row(row) for row in rows]

    def get_escalations(self, run_id: str) -> list[dict[str, Any]]:
        """Return persisted escalations for one run."""
        self.initialize()
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM escalations WHERE run_id = ? ORDER BY escalation_id", (run_id,)
            ).fetchall()
        return [self._escalation_row(row) for row in rows]

    def get_metrics(self, run_id: str) -> dict[str, Any] | None:
        """Aggregate measured latency and model usage for one run."""
        self.initialize()
        with self.database.connect() as connection:
            run = connection.execute(
                "SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if run is None:
                return None
            events = connection.execute(
                "SELECT * FROM agent_events WHERE run_id = ? ORDER BY event_id", (run_id,)
            ).fetchall()
            finding_count = connection.execute(
                "SELECT COUNT(*) FROM findings WHERE run_id = ?", (run_id,)
            ).fetchone()[0]
            escalation_count = connection.execute(
                "SELECT COUNT(*) FROM escalations WHERE run_id = ?", (run_id,)
            ).fetchone()[0]
        event_rows = [self._event_row(row) for row in events]
        model_calls = sum(int(event["model_calls"] or 0) for event in event_rows)
        input_tokens = (
            sum(
                int(event["input_tokens"])
                for event in event_rows
                if event["input_tokens"] is not None
            )
            if any(event["input_tokens"] is not None for event in event_rows)
            else None
        )
        output_tokens = (
            sum(
                int(event["output_tokens"])
                for event in event_rows
                if event["output_tokens"] is not None
            )
            if any(event["output_tokens"] is not None for event in event_rows)
            else None
        )
        costs = [
            Decimal(event["estimated_cost_usd"])
            for event in event_rows
            if event["estimated_cost_usd"] is not None
        ]
        estimated_cost = sum(costs, Decimal("0")) if costs else None
        per_agent: dict[str, dict[str, Any]] = {}
        for event in event_rows:
            bucket = per_agent.setdefault(
                event["agent_name"],
                {"events": 0, "latency_ms": 0.0, "model_calls": 0},
            )
            bucket["events"] += 1
            bucket["latency_ms"] = round(bucket["latency_ms"] + event["latency_ms"], 3)
            bucket["model_calls"] += event["model_calls"]
        return {
            "run_id": run_id,
            "status": run["status"],
            "latency_ms": run["latency_ms"],
            "model_calls": model_calls,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "estimated_cost_usd": (str(estimated_cost) if estimated_cost is not None else None),
            "agent_event_count": len(event_rows),
            "finding_count": int(finding_count),
            "escalation_count": int(escalation_count),
            "per_agent": per_agent,
        }

    def get_human_reviews(self, run_id: str) -> list[dict[str, Any]]:
        """Return advisory human review decisions for one run."""
        self.initialize()
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM human_reviews WHERE run_id = ? ORDER BY review_id", (run_id,)
            ).fetchall()
        return [self._review_row(row) for row in rows]

    # ---------------------------------------------------------------- internals

    def _upsert_run(self, connection: sqlite3.Connection, result: AgentResult) -> None:
        payload = result.payload if isinstance(result.payload, dict) else {}
        governance = payload.get("governance") if isinstance(payload, dict) else None
        recommendation = None
        recommended_supplier = None
        if isinstance(governance, dict):
            recommendation = governance.get("recommendation")
            recommended_supplier = governance.get("recommended_supplier_id")
        collected_at = _now_iso()
        connection.execute(
            """
            INSERT INTO workflow_runs (
                run_id, pack_id, synthetic, agent_name, status, summary, recommendation,
                recommended_supplier_id, confidence_score, started_at, completed_at,
                latency_ms, model_calls, input_tokens, output_tokens, estimated_cost_usd,
                schema_version, payload_json, result_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                pack_id = excluded.pack_id,
                synthetic = excluded.synthetic,
                status = excluded.status,
                summary = excluded.summary,
                recommendation = COALESCE(excluded.recommendation, workflow_runs.recommendation),
                recommended_supplier_id = COALESCE(
                    excluded.recommended_supplier_id,
                    workflow_runs.recommended_supplier_id
                ),
                confidence_score = COALESCE(
                    excluded.confidence_score, workflow_runs.confidence_score
                ),
                started_at = excluded.started_at,
                completed_at = excluded.completed_at,
                latency_ms = excluded.latency_ms,
                model_calls = excluded.model_calls,
                input_tokens = excluded.input_tokens,
                output_tokens = excluded.output_tokens,
                estimated_cost_usd = excluded.estimated_cost_usd,
                schema_version = excluded.schema_version,
                payload_json = excluded.payload_json,
                result_json = excluded.result_json,
                updated_at = excluded.updated_at
            """,
            (
                result.run_id,
                result.pack_id,
                1 if result.synthetic else 0,
                result.agent_name.value,
                result.status.value,
                result.summary,
                recommendation,
                recommended_supplier,
                result.confidence.score if result.confidence is not None else None,
                result.started_at.isoformat(),
                result.completed_at.isoformat(),
                result.telemetry.latency_ms,
                result.telemetry.model_calls,
                result.telemetry.input_tokens,
                result.telemetry.output_tokens,
                (
                    str(result.telemetry.estimated_cost_usd)
                    if result.telemetry.estimated_cost_usd is not None
                    else None
                ),
                result.schema_version,
                _json(payload),
                result.model_dump_json(),
                collected_at,
                collected_at,
            ),
        )

    def _insert_event(self, connection: sqlite3.Connection, result: AgentResult) -> None:
        connection.execute(
            """
            INSERT INTO agent_events (
                run_id, agent_name, status, summary, started_at, completed_at, latency_ms,
                model, prompt_version, model_calls, input_tokens, output_tokens,
                estimated_cost_usd, findings_count, escalations_count,
                contradictions_count, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.run_id,
                result.agent_name.value,
                result.status.value,
                result.summary,
                result.started_at.isoformat(),
                result.completed_at.isoformat(),
                result.telemetry.latency_ms,
                result.telemetry.model,
                result.telemetry.prompt_version,
                result.telemetry.model_calls,
                result.telemetry.input_tokens,
                result.telemetry.output_tokens,
                (
                    str(result.telemetry.estimated_cost_usd)
                    if result.telemetry.estimated_cost_usd is not None
                    else None
                ),
                len(result.findings),
                len(result.escalations),
                len(result.contradictions),
                _json(result.payload),
                _now_iso(),
            ),
        )

    def _insert_findings(self, connection: sqlite3.Connection, result: AgentResult) -> None:
        for finding in result.findings:
            connection.execute(
                """
                INSERT OR REPLACE INTO findings (
                    run_id, finding_id, agent_name, category, status, statement,
                    evidence_ids_json, confidence_score, subject_id, assumptions_json,
                    limitations_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.run_id,
                    finding.finding_id,
                    result.agent_name.value,
                    finding.category,
                    finding.status.value,
                    finding.statement,
                    _json(finding.evidence_ids),
                    finding.confidence.score,
                    finding.subject_id,
                    _json(finding.assumptions),
                    _json(finding.limitations),
                    _now_iso(),
                ),
            )

    def _insert_escalations(self, connection: sqlite3.Connection, result: AgentResult) -> None:
        for escalation in result.escalations:
            connection.execute(
                """
                INSERT OR REPLACE INTO escalations (
                    run_id, escalation_id, agent_name, code, severity, message,
                    missing_evidence_json, suggested_owner, blocking, subject_id,
                    evidence_ids_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.run_id,
                    escalation.escalation_id,
                    result.agent_name.value,
                    escalation.code.value,
                    escalation.severity.value,
                    escalation.message,
                    _json(escalation.missing_evidence),
                    escalation.suggested_owner,
                    1 if escalation.blocking else 0,
                    escalation.subject_id,
                    _json(escalation.evidence_ids),
                    _now_iso(),
                ),
            )

    @staticmethod
    def _run_row(row: sqlite3.Row) -> dict[str, Any]:
        payload = json.loads(row["payload_json"])
        result = json.loads(row["result_json"])
        return {
            "run_id": row["run_id"],
            "pack_id": row["pack_id"],
            "synthetic": bool(row["synthetic"]),
            "agent_name": row["agent_name"],
            "status": row["status"],
            "summary": row["summary"],
            "recommendation": row["recommendation"],
            "recommended_supplier_id": row["recommended_supplier_id"],
            "confidence_score": row["confidence_score"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "latency_ms": row["latency_ms"],
            "model_calls": row["model_calls"],
            "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"],
            "estimated_cost_usd": row["estimated_cost_usd"],
            "schema_version": row["schema_version"],
            "payload": payload,
            "result": result,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _event_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "event_id": row["event_id"],
            "run_id": row["run_id"],
            "agent_name": row["agent_name"],
            "status": row["status"],
            "summary": row["summary"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "latency_ms": row["latency_ms"],
            "model": row["model"],
            "prompt_version": row["prompt_version"],
            "model_calls": row["model_calls"],
            "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"],
            "estimated_cost_usd": row["estimated_cost_usd"],
            "findings_count": row["findings_count"],
            "escalations_count": row["escalations_count"],
            "contradictions_count": row["contradictions_count"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
        }

    @staticmethod
    def _finding_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "run_id": row["run_id"],
            "finding_id": row["finding_id"],
            "agent_name": row["agent_name"],
            "category": row["category"],
            "status": row["status"],
            "statement": row["statement"],
            "evidence_ids": json.loads(row["evidence_ids_json"]),
            "confidence_score": row["confidence_score"],
            "subject_id": row["subject_id"],
            "assumptions": json.loads(row["assumptions_json"]),
            "limitations": json.loads(row["limitations_json"]),
            "created_at": row["created_at"],
        }

    @staticmethod
    def _escalation_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "run_id": row["run_id"],
            "escalation_id": row["escalation_id"],
            "agent_name": row["agent_name"],
            "code": row["code"],
            "severity": row["severity"],
            "message": row["message"],
            "missing_evidence": json.loads(row["missing_evidence_json"]),
            "suggested_owner": row["suggested_owner"],
            "blocking": bool(row["blocking"]),
            "subject_id": row["subject_id"],
            "evidence_ids": json.loads(row["evidence_ids_json"]),
            "created_at": row["created_at"],
        }

    @staticmethod
    def _review_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "review_id": row["review_id"],
            "run_id": row["run_id"],
            "decision": row["decision"],
            "reviewer": row["reviewer"],
            "rationale": row["rationale"],
            "advisory": bool(row["advisory"]),
            "created_at": row["created_at"],
        }
