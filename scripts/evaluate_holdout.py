"""Generate Markdown and JSON from the frozen synthetic evaluation inputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from xml.etree import ElementTree

from procureguard.services.evaluation import run_heldout_evaluation


def _regression_counts(path: Path) -> dict[str, int | float]:
    root = ElementTree.parse(path).getroot()
    suites = list(root.iter("testsuite"))
    counts = {
        field: sum(int(suite.get(field, 0)) for suite in suites)
        for field in ("tests", "failures", "errors", "skipped")
    }
    total = counts["tests"] - counts["skipped"]
    passed = total - counts["failures"] - counts["errors"]
    return {
        "passed": passed,
        "total": total,
        "percent": round(passed * 100 / total, 2) if total else 0,
        **counts,
    }


def _markdown(report: dict) -> str:
    lines = [
        "# ProcureGuard AI synthetic held-out evaluation",
        "",
        "This report measures the committed synthetic corpus against manually specified expectations.",
        "Citation scoring checks the document, page and expected text for nine material field",
        "samples. Ledger integrity checks references across each workflow envelope.",
        "Latency is local wall-clock time from fixture file ingestion through the final assessment.",
        "The unsupported-price case uses an injected fixture extractor. Provider usage is outside this evaluation.",
        "",
        f"Fixture SHA-256 `{report['fixture_sha256']}`",
        "",
        "| Metric | Passed | Total | Actual | Target |",
        "|---|---:|---:|---:|---:|",
    ]
    for key, score in report["metrics"].items():
        target = report["targets"].get(key)
        target_label = f"{target}%" if target is not None else "—"
        lines.append(
            f"| {key.replace('_', ' ').capitalize()} | {score['passed']} | "
            f"{score['total']} | {score['percent']:.2f}% | {target_label} |"
        )
    latency = report["latency_ms"]
    lines.extend(
        [
            "",
            f"Latency across {latency['samples']} workflow cases had a median of "
            f"{latency['median']:.2f} ms and a range of {latency['min']:.2f} to {latency['max']:.2f} ms.",
            "",
            "## Case outcomes",
            "",
            "| Scenario | Check | Expected | Actual | Result |",
            "|---|---|---|---|---|",
        ]
    )
    for scenario in report["scenarios"]:
        for check in scenario["checks"]:
            expected = json.dumps(check["expected"], ensure_ascii=False).replace("|", "\\|")
            actual = json.dumps(check["actual"], ensure_ascii=False).replace("|", "\\|")
            state = "Pass" if check["passed"] else "Fail"
            lines.append(
                f"| {scenario['id']} | {check['metric']} · {check['label']} "
                f"| `{expected}` | `{actual}` | {state} |"
            )
    lines.extend(
        [
            "",
            "## Failures",
            "",
            *(
                [
                    f"- {item['scenario']} · {item['metric']} · {item['label']}"
                    for item in report["failures"]
                ]
                or ["No held-out check failed."]
            ),
            "",
            "## Reproduce",
            "",
            "```powershell",
            r".\.venv\Scripts\python.exe -m pytest -q --junitxml=artifacts/phase-b-pytest.xml",
            r".\.venv\Scripts\python.exe scripts/evaluate_holdout.py --junit artifacts/phase-b-pytest.xml",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    """Run the evaluation and write both report formats."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", type=Path, help="Optional actual pytest JUnit result")
    parser.add_argument("--output", type=Path, default=Path("docs"))
    args = parser.parse_args()
    report = run_heldout_evaluation()
    if args.junit:
        report["metrics"]["regression_test_pass_rate"] = _regression_counts(args.junit)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "evaluation-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    (args.output / "evaluation-report.md").write_text(_markdown(report), encoding="utf-8")
    print(json.dumps({"metrics": report["metrics"], "failures": len(report["failures"])}, indent=2))
    regression = report["metrics"].get("regression_test_pass_rate")
    if report["failures"] or (regression and regression["passed"] != regression["total"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
