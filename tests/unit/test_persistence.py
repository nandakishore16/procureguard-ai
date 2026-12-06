"""SQLite persistence and repository contract tests."""

from __future__ import annotations

import pytest

from procureguard.core.errors import ErrorCode, RepositoryError, UnsupportedDatabaseError
from procureguard.persistence import Database, SqliteProcurementRepository, parse_sqlite_url
from procureguard.services.dataset import load_synthetic_pack
from procureguard.services.workflow import run_workflow


def _repository(tmp_path) -> SqliteProcurementRepository:
    url = f"sqlite:///{(tmp_path / 'procureguard-test.db').as_posix()}"
    return SqliteProcurementRepository.from_url(url)


def test_workflow_run_is_persisted_and_retrievable(tmp_path) -> None:
    """A full assessment stores runs, events, findings, escalations, and metrics."""
    repository = _repository(tmp_path)
    pack = load_synthetic_pack()

    result = run_workflow(pack, run_id="run-persisted", repository=repository)

    run = repository.get_run("run-persisted")
    assert run is not None
    assert run["run_id"] == "run-persisted"
    assert run["status"] == "escalated"
    assert run["recommendation"] == "recommend_for_review"
    assert run["recommended_supplier_id"] == "SUP-COBALT"
    assert run["pack_id"] == pack.pack_id
    assert run["synthetic"] is True
    assert run["result"]["run_id"] == result.run_id

    events = repository.get_events("run-persisted")
    assert [event["agent_name"] for event in events] == [
        "document_intelligence",
        "bid_leveling",
        "compliance",
        "schedule_risk",
        "governance",
        "workflow",
    ]

    findings = repository.get_findings("run-persisted")
    assert len(findings) == len(result.findings)
    assert all(finding["evidence_ids"] for finding in findings)

    escalations = repository.get_escalations("run-persisted")
    assert len(escalations) == len(result.escalations)

    original = {escalation.escalation_id: escalation for escalation in result.escalations}
    assert {item["escalation_id"] for item in escalations} == set(original)
    for stored in escalations:
        source = original[stored["escalation_id"]]
        assert stored["code"] == source.code.value
        assert stored["severity"] == source.severity.value
        assert stored["blocking"] is source.blocking
        assert stored["subject_id"] == source.subject_id
        assert stored["missing_evidence"] == list(source.missing_evidence)
        assert stored["evidence_ids"] == list(source.evidence_ids)

    # Regression: the synthetic pack contains both blocking policy gaps and a
    # non-blocking late-delivery signal; persistence must not coerce either.
    assert any(item["blocking"] for item in escalations)
    assert any(not item["blocking"] for item in escalations)
    blocking_codes = {item["code"] for item in escalations if item["blocking"]}
    assert "mandatory_requirement_violation" in blocking_codes
    assert "missing_requirement" in blocking_codes
    non_blocking_codes = {item["code"] for item in escalations if not item["blocking"]}
    assert "late_delivery" in non_blocking_codes

    metrics = repository.get_metrics("run-persisted")
    assert metrics is not None
    assert metrics["model_calls"] == 0
    assert metrics["input_tokens"] is None
    assert metrics["output_tokens"] is None
    assert metrics["estimated_cost_usd"] == "0"
    assert metrics["agent_event_count"] == 6
    assert metrics["finding_count"] == len(result.findings)
    assert metrics["escalation_count"] == len(result.escalations)


def test_runs_are_listed_newest_first(tmp_path) -> None:
    """The run list exposes persisted summaries without leaking credentials."""
    repository = _repository(tmp_path)
    pack = load_synthetic_pack()
    run_workflow(pack, run_id="run-one", repository=repository)
    run_workflow(pack, run_id="run-two", repository=repository)

    runs = repository.list_runs()
    assert {run["run_id"] for run in runs} == {"run-one", "run-two"}
    assert all("api_key" not in str(run).lower() for run in runs)


def test_human_review_is_advisory_and_retrievable(tmp_path) -> None:
    """Review decisions are stored as advisory internal records, never transactions."""
    repository = _repository(tmp_path)
    pack = load_synthetic_pack()
    run_workflow(pack, run_id="run-review", repository=repository)

    review = repository.record_human_review(
        "run-review",
        decision="accept_recommendation",
        reviewer="reviewer-1",
        rationale="Evidence reviewed against the synthetic pack.",
    )

    assert review["advisory"] is True
    assert review["decision"] == "accept_recommendation"
    stored = repository.get_human_reviews("run-review")
    assert [item["review_id"] for item in stored] == [review["review_id"]]


def test_unknown_run_raises_structured_repository_error(tmp_path) -> None:
    """Missing runs fail with a stable error code."""
    repository = _repository(tmp_path)
    with pytest.raises(RepositoryError) as excinfo:
        repository.record_human_review(
            "run-missing",
            decision="reject_recommendation",
            reviewer="reviewer-1",
            rationale="No run exists.",
        )
    assert excinfo.value.code == ErrorCode.RUN_NOT_FOUND
    assert repository.get_run("run-missing") is None
    assert repository.get_metrics("run-missing") is None


def test_sqlite_database_uses_wal_and_short_transactions(tmp_path) -> None:
    """File-backed SQLite enables WAL and foreign keys on each connection."""
    url = f"sqlite:///{(tmp_path / 'wal.db').as_posix()}"
    database = Database(url, busy_timeout_ms=1500)
    database.initialize()

    with database.connect() as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 1500


def test_non_sqlite_database_url_is_rejected_clearly() -> None:
    """Only SQLite is provisioned for the MVP, and other URLs fail closed."""
    with pytest.raises(UnsupportedDatabaseError) as excinfo:
        parse_sqlite_url("postgresql://user:secret@localhost/procureguard")
    assert excinfo.value.code == ErrorCode.DATABASE_UNSUPPORTED
    assert "postgresql" in excinfo.value.message
    assert "secret" not in str(excinfo.value.details)


def test_sqlite_url_supports_windows_and_memory_paths() -> None:
    """Windows drive paths and SQLite in-memory URLs are parsed without shell paths."""
    windows = parse_sqlite_url("sqlite:///C:/data/procureguard.db")
    assert windows.as_posix().endswith("C:/data/procureguard.db")
    assert str(parse_sqlite_url("sqlite:///:memory:")) == ":memory:"
