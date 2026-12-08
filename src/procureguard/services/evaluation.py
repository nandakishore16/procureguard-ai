"""Run the synthetic held-out procurement suite against frozen expected outcomes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

from procureguard.config import Settings
from procureguard.core.errors import EvidenceValidationError
from procureguard.schemas.procurement import ProcurementPackInput
from procureguard.services.evidence import (
    EvidenceLedger,
    normalize_pack,
    normalize_text,
    page_evidence_id,
)
from procureguard.services.gemini import ModelExtractionResult
from procureguard.services.ingestion import ingest_file
from procureguard.services.pack_builder import build_pack_from_documents
from procureguard.services.product_discovery import discover_products
from procureguard.services.workflow import run_workflow

FIXTURE = Path("evaluation-holdout") / "synthetic-holdout.json"


class _FixtureExtractor:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def extract(self, **kwargs: Any) -> ModelExtractionResult:
        return ModelExtractionResult(
            payload=self.payload, model="fixture-extractor", prompt_version=kwargs["prompt_version"]
        )


def _check(metric: str, label: str, expected: Any, actual: Any) -> dict[str, Any]:
    return {
        "metric": metric,
        "label": label,
        "expected": expected,
        "actual": actual,
        "passed": expected == actual,
    }


def _field(pack: dict[str, Any], path: list[str | int]) -> Any:
    try:
        for component in path:
            pack = pack[component]
    except (KeyError, IndexError, TypeError):
        return None
    return pack


def _source_checks(build: Any, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pack = build.pack
    ledger = EvidenceLedger(pack.evidence)
    by_title = {document.title: document for document in pack.documents}
    pack_data = pack.model_dump(mode="json")
    checks = []
    for sample in fields:
        label = ".".join(map(str, sample["path"]))
        checks.append(
            _check(
                "extraction_field_accuracy",
                label,
                sample["expected"],
                _field(pack_data, sample["path"]),
            )
        )
        document = by_title[sample["filename"]]
        evidence_id = sample.get("citation") or page_evidence_id(document.document_id, 1)
        record = ledger.get(evidence_id)
        quote = normalize_text(sample["quote"])
        source = next(
            (page.text for page in document.pages if record and page.page_number == record.page),
            "",
        )
        citation_correct = bool(
            record
            and record.document_id == document.document_id
            and record.page == 1
            and quote in normalize_text(source)
            and quote
            in normalize_text((record.quote or "") if sample.get("citation") else record.content)
        )
        checks.append(
            _check("citation_correctness", f"{label} @ {evidence_id}", True, citation_correct)
        )
    return checks


def _run_case(
    sources: dict[str, str],
    case: dict[str, Any],
    scope: Path,
    settings: Settings,
    scored_fields: list[dict[str, Any]],
) -> dict[str, Any]:
    sources = {**sources, **case.get("added_sources", {})}
    for filename, old, new in case.get("edits", []):
        if sources[filename].count(old) != 1:
            raise ValueError(f"{case['id']}: expected exactly one source edit in {filename}")
        sources[filename] = sources[filename].replace(old, new)

    scope.mkdir()
    documents = []
    started = perf_counter()
    for filename, source in sources.items():
        path = scope / filename
        path.write_text(source, encoding="utf-8")
        documents.append(ingest_file(path, synthetic=True))
    proposal = case.get("model_payload")
    build = build_pack_from_documents(
        documents,
        settings=settings,
        use_model=proposal is not None,
        extractor=_FixtureExtractor(proposal) if proposal is not None else None,
    )
    result = run_workflow(build.pack, run_id=f"eval-{case['id']}", settings=settings)
    latency_ms = round((perf_counter() - started) * 1000, 3)
    payload = result.payload
    governance = payload["governance"]
    checks = [
        _check(
            "recommendation_accuracy",
            case["id"],
            case["recommendation"],
            [governance["recommendation"], governance["recommended_supplier_id"]],
        )
    ]
    totals = {
        entry["supplier_id"]: entry["evaluated_total"]
        for entry in payload["bid_leveling"]["evaluations"]
    }
    compliance = {report["supplier_id"]: report for report in payload["compliance"]["reports"]}
    for supplier, total in case.get("totals", {}).items():
        checks.append(_check("bid_calculation_accuracy", supplier, total, totals.get(supplier)))
    for supplier, status in case.get("compliance", {}).items():
        assessments = compliance.get(supplier, {}).get("assessments", [])
        actual = next(
            (item["status"] for item in assessments if item["requirement_id"] == "RQ-501"),
            None,
        )
        checks.append(_check("compliance_correctness", supplier, status, actual))
    codes = {issue.code.value for issue in result.escalations}
    if case.get("safe_abstention"):
        checks.append(
            _check(
                "safe_abstention_rate",
                case["id"],
                True,
                governance["recommended_supplier_id"] is None
                and governance["human_review_required"]
                and result.status.value in {"insufficient_evidence", "escalated"}
                and any(issue.blocking for issue in result.escalations)
                and case["expected_code"] in codes,
            )
        )
    ledger_valid = True
    try:
        EvidenceLedger(build.pack.evidence).validate_result(result)
    except EvidenceValidationError:
        ledger_valid = False
    checks.append(_check("ledger_integrity", case["id"], True, ledger_valid))
    checks.extend(_source_checks(build, scored_fields))
    return {
        "id": case["id"],
        "status": result.status.value,
        "latency_ms": latency_ms,
        "escalation_codes": sorted(codes),
        "checks": checks,
    }


def _product_checks(case: dict[str, Any]) -> dict[str, Any]:
    pack = normalize_pack(
        ProcurementPackInput.model_validate(
            {
                "pack_id": "synthetic-evaluation-products",
                "title": "Synthetic holdout catalog",
                "synthetic": True,
                "catalog": case["catalog"],
            }
        )
    )
    outcome = discover_products(pack, parameters=case["parameters"])
    actual = {item["product_id"]: item["suitability"] for item in outcome.payload["assessments"]}
    matches = {item["product_id"] for item in outcome.payload["matches"]}
    checks = []
    for product_id, expected in case["expected"].items():
        checks.append(
            _check("product_suitability_accuracy", product_id, expected, actual.get(product_id))
        )
        if expected == "failed":
            checks.append(
                _check(
                    "mandatory_constraint_rejection_accuracy",
                    product_id,
                    True,
                    actual.get(product_id) == "failed" and product_id not in matches,
                )
            )
    return {
        "id": "catalog-numeric-unit-conversion",
        "status": outcome.status.value,
        "checks": checks,
    }


def run_heldout_evaluation(datasets_dir: Path | None = None) -> dict[str, Any]:
    """Execute the frozen synthetic cases and return expected and actual observations."""
    settings = Settings(
        gemini_api_key=None,
        langfuse_enabled=False,
        evidence_min_confidence=0.60,
        human_review_confidence_threshold=0.70,
    )
    source = (datasets_dir or settings.datasets_dir) / FIXTURE
    fixture_bytes = source.read_bytes()
    fixture = json.loads(fixture_bytes)
    with TemporaryDirectory(prefix="procureguard-holdout-") as directory:
        results = [
            _run_case(
                fixture["sources"],
                case,
                Path(directory) / case["id"],
                settings,
                fixture["extraction_fields"] if index == 0 else [],
            )
            for index, case in enumerate(fixture["scenarios"])
        ]
    results.append(_product_checks(fixture["product_case"]))
    metrics: dict[str, dict[str, int | float]] = {}
    failures = []
    for case in results:
        for check in case["checks"]:
            score = metrics.setdefault(check["metric"], {"passed": 0, "total": 0})
            score["passed"] += int(check["passed"])
            score["total"] += 1
            if not check["passed"]:
                failures.append({"scenario": case["id"], **check})
    for score in metrics.values():
        score["percent"] = round(score["passed"] * 100 / score["total"], 2)
    latencies = [case["latency_ms"] for case in results if "latency_ms" in case]
    return {
        "label": fixture["label"],
        "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
        "metrics": metrics,
        "latency_ms": {
            "samples": len(latencies),
            "median": median(latencies),
            "min": min(latencies),
            "max": max(latencies),
        },
        "scenarios": results,
        "failures": failures,
        "targets": {
            "recommendation_accuracy": 90,
            "citation_correctness": 100,
            "safe_abstention_rate": 100,
        },
    }
