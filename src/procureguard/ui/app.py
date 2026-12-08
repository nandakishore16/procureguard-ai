"""Gradio enterprise reviewer interface for ProcureGuard AI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import gradio as gr
import pandas as pd

from procureguard.config import Settings, get_settings
from procureguard.persistence.repository import SqliteProcurementRepository
from procureguard.schemas.procurement import ProcurementPackInput
from procureguard.services.dataset import list_synthetic_datasets, load_dataset_pack
from procureguard.services.evaluation import run_heldout_evaluation
from procureguard.services.evidence import normalize_pack
from procureguard.services.ingestion import ingest_file
from procureguard.services.invocation import new_run_id
from procureguard.services.pack_builder import build_pack_from_documents
from procureguard.services.uploads import save_upload_bytes
from procureguard.services.workflow import run_workflow

SYNTHETIC_NOTICE = "SYNTHETIC/DEMO DATA: This bundled dataset is fictional and labeled synthetic. Not real supplier or project data."
USER_NOTICE = "USER-SUPPLIED DATA: This content was provided by the user. Read-only decision support only; not a procurement transaction."
UPLOAD_NOTICE = (
    "UPLOADED DOCUMENTS EXTRACTED INTO A PROCUREMENT PACK. "
    "RFQ, quotation, requirement, submittal, and schedule facts are accepted only when "
    "document evidence supports them. Missing or contradictory facts are escalated; no "
    "synthetic values are substituted."
)


def _settings_repo(
    settings: Settings | None = None,
) -> tuple[Settings, SqliteProcurementRepository]:
    s = settings or get_settings()
    s.ensure_local_directories()
    repo = SqliteProcurementRepository.from_url(
        s.resolved_database_url, busy_timeout_ms=s.database_busy_timeout_ms
    )
    repo.initialize()
    return s, repo


def _dataset_choices(settings: Settings) -> list[str]:
    return [d["dataset_id"] for d in list_synthetic_datasets(settings.datasets_dir)] or [
        "dc-electrical-01"
    ]


def _load_dataset_preview(dataset_id: str, settings: Settings | None = None) -> tuple[str, str]:
    s, _ = _settings_repo(settings)
    pack = load_dataset_pack(dataset_id, root=s.datasets_dir)
    preview = {
        "pack_id": pack.pack_id,
        "title": pack.title,
        "synthetic": pack.synthetic,
        "currency": pack.currency,
        "documents": len(pack.documents),
        "quotations": len(pack.quotations),
        "requirements": len(pack.technical_requirements),
        "schedule_tasks": len(pack.schedule.tasks) if pack.schedule else 0,
        "evidence_records": len(pack.evidence),
    }
    return json.dumps(preview, indent=2), SYNTHETIC_NOTICE


def _safe_json_loads(text: str) -> Any:
    return json.loads(text)


def _evidence_map_for_pack(pack) -> dict[str, dict[str, Any]]:
    return {e.evidence_id: e.model_dump(mode="json") for e in pack.evidence}


def _result_to_report(
    result, evidence_map: dict[str, dict[str, Any]], source_notice: str
) -> dict[str, Any]:
    return {
        "source_notice": source_notice,
        "result": result.model_dump(mode="json"),
        "evidence_index": evidence_map,
        "generated_at": result.completed_at.isoformat(),
    }


def _ingest_uploaded_files(uploaded_files: list[Any] | None, settings: Settings) -> list[Any]:
    """Copy uploaded files to the local artifacts folder and ingest them read-only."""
    docs = []
    for f in uploaded_files or []:
        path = Path(f if isinstance(f, (str, Path)) else f.name)
        max_bytes = settings.max_upload_mb * 1024 * 1024
        with path.open("rb") as stream:
            data = stream.read(max_bytes + 1)
        stored = save_upload_bytes(
            data, path.name, Path(settings.artifacts_dir) / "uploads", max_bytes=max_bytes
        )
        docs.append(
            ingest_file(
                stored,
                synthetic=False,
                max_bytes=settings.max_upload_mb * 1024 * 1024,
            )
        )
    return docs


def preview_uploaded_documents(
    uploaded_files: list[Any] | None, settings: Settings | None = None
) -> tuple[str, str]:
    """Build and preview a pack from uploaded documents without running the graph."""
    s, _ = _settings_repo(settings)
    if not uploaded_files:
        return "{}", "Select at least one document before previewing extraction."
    run_id = new_run_id()
    try:
        docs = _ingest_uploaded_files(uploaded_files, s)
        build = build_pack_from_documents(
            docs,
            pack_id=f"upload-preview-{run_id[:8]}",
            title="Uploaded document pack (extraction preview)",
        )
        preview = {
            "status": build.status,
            "summary": build.summary,
            "blocking_issues": [
                issue.model_dump(mode="json") for issue in build.issues if issue.blocking
            ],
            "issues": [issue.model_dump(mode="json") for issue in build.issues],
            "missing_information": sorted(
                {item for issue in build.issues for item in issue.missing if item}
            ),
            "documents": [document.document_id for document in build.pack.documents],
            "rfq_lines": len(build.pack.rfq.line_items) if build.pack.rfq else 0,
            "quotations": len(build.pack.quotations),
            "requirements": len(build.pack.technical_requirements),
            "submittals": len(build.pack.submittals),
            "schedule_tasks": len(build.pack.schedule.tasks) if build.pack.schedule else 0,
            "catalog_entries": len(build.pack.catalog.entries) if build.pack.catalog else 0,
        }
        notice = (
            UPLOAD_NOTICE
            if build.status == "ok"
            else "UPLOADED DOCUMENTS ARE INSUFFICIENT FOR A COMPLETE ASSESSMENT. "
            "Review the missing information; the workflow will fail closed instead of guessing."
        )
        return json.dumps(preview, indent=2, default=str), notice
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, indent=2), (
            "Document extraction failed safely; no pack was produced."
        )


def run_ui_assessment(
    dataset_id: str,
    custom_json: str,
    uploaded_files: list[Any] | None,
    use_model: bool,
    include_product_discovery: bool,
    product_category: str,
    max_price: str,
    settings: Settings | None = None,
    *,
    required_attributes: str = "",
    optional_attributes: str = "",
) -> dict[str, Any]:
    s, repo = _settings_repo(settings)
    run_id = new_run_id()
    params: dict[str, Any] = {"use_model": bool(use_model)}
    if include_product_discovery:
        params["include_product_discovery"] = True
        params["category"] = product_category.strip()
        if (max_price or "").strip():
            params["max_price"] = max_price.strip()

    evidence_map: dict[str, dict[str, Any]] = {}
    source_notice = SYNTHETIC_NOTICE
    try:
        if include_product_discovery:
            for name, raw in (
                ("required_attributes", required_attributes),
                ("optional_attributes", optional_attributes),
            ):
                if (raw or "").strip():
                    params[name] = _safe_json_loads(raw)
        if (custom_json or "").strip():
            raw = _safe_json_loads(custom_json)
            pack = normalize_pack(ProcurementPackInput.model_validate(raw))
            source_notice = SYNTHETIC_NOTICE if pack.synthetic else USER_NOTICE
            evidence_map = _evidence_map_for_pack(pack)
        elif uploaded_files:
            docs = _ingest_uploaded_files(uploaded_files, s)
            build = build_pack_from_documents(
                docs,
                pack_id=f"upload-{run_id[:8]}",
                title="Uploaded document pack",
                use_model=use_model,
                settings=s,
            )
            pack = build.pack
            blocking = [issue for issue in build.issues if issue.blocking]
            source_notice = (
                UPLOAD_NOTICE
                if build.status == "ok"
                else "UPLOADED DOCUMENTS ARE INSUFFICIENT FOR A COMPLETE ASSESSMENT. "
                f"{len(blocking)} blocking extraction issue(s) were found; the workflow "
                "will fail closed and list the missing information."
            )
            evidence_map = _evidence_map_for_pack(pack)
        else:
            pack = load_dataset_pack(dataset_id or "dc-electrical-01", root=s.datasets_dir)
            source_notice = SYNTHETIC_NOTICE
            evidence_map = _evidence_map_for_pack(pack)

        result = run_workflow(pack, run_id=run_id, parameters=params, settings=s, repository=repo)
        report = _result_to_report(result, evidence_map, source_notice)
        return {
            "ok": True,
            "run_id": run_id,
            "result": result,
            "report": report,
            "source_notice": source_notice,
            "repo": repo,
            "settings": s,
        }
    except Exception as exc:
        return {
            "ok": False,
            "run_id": run_id,
            "error": f"{type(exc).__name__}: {exc}",
            "source_notice": source_notice,
            "repo": repo,
            "settings": s,
        }


def _df(rows: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(rows) if rows else pd.DataFrame()


def _safe_float(value: Any) -> float | None:
    """Convert numeric-like values to float for charts; preserve missing as None.

    Unknown/missing values return None. Valid zero is preserved.
    """
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _display(value: Any, unavailable: str = "Unavailable") -> Any:
    """Display missing values as Unavailable/N/A while keeping valid zeros."""
    return unavailable if value is None or value == "" else value


def _render(out: dict[str, Any]) -> tuple[Any, ...]:
    empty = _df([])
    if not out.get("ok"):
        msg = out.get("error", "Unknown error")
        return (
            msg,
            out.get("source_notice", ""),
            out.get("run_id", ""),
            "error",
            "",
            "",
            "{}",
            "{}",
            msg,
            empty,
            empty,
            empty,
            "No chart data.",
            empty,
            empty,
            empty,
            "No chart data.",
            "[]",
            "[]",
            "{}",
            msg,
            empty,
            empty,
            empty,
            "{}",
            msg,
            empty,
            msg,
        )
    result = out["result"]
    report = out["report"]
    repo = out["repo"]
    gov = result.payload.get("governance", {}) or {}
    bid = result.payload.get("bid_leveling", {}) or {}
    comp = result.payload.get("compliance", {}) or {}
    sched = result.payload.get("schedule_risk", {}) or {}
    disc = result.payload.get("product_discovery")

    summary = (
        f"Run ID: {result.run_id}\n"
        f"Pack: {result.pack_id} (synthetic={result.synthetic})\n"
        f"Status: {result.status.value}\n"
        f"Recommendation: {gov.get('recommendation', 'n/a')}\n"
        f"Recommended supplier: {gov.get('recommended_supplier_id') or 'none'}\n"
        f"Human review required: {gov.get('human_review_required', True)}\n"
        f"Confidence: {result.confidence.score if result.confidence else 'n/a'}\n"
        f"Findings: {len(result.findings)} | Escalations: {len(result.escalations)} | Contradictions: {len(result.contradictions)}\n"
        f"Summary: {result.summary}"
    )
    metrics = {
        "latency_ms": result.telemetry.latency_ms,
        "model": result.telemetry.model,
        "prompt_version": result.telemetry.prompt_version,
        "model_calls": result.telemetry.model_calls,
        "model_attempted": getattr(
            result.telemetry, "model_attempted", result.telemetry.model_calls > 0
        ),
        "model_succeeded": getattr(
            result.telemetry, "model_succeeded", result.telemetry.model_calls > 0
        ),
        "model_failed": getattr(result.telemetry, "model_failed", False),
        "deterministic_execution": (
            not getattr(result.telemetry, "model_attempted", result.telemetry.model_calls > 0)
            and result.telemetry.model_calls == 0
        ),
        "input_tokens": result.telemetry.input_tokens,
        "output_tokens": result.telemetry.output_tokens,
        "estimated_cost_usd": str(result.telemetry.estimated_cost_usd)
        if result.telemetry.estimated_cost_usd is not None
        else None,
        "execution_mode": (
            "deterministic"
            if not getattr(result.telemetry, "model_attempted", result.telemetry.model_calls > 0)
            and result.telemetry.model_calls == 0
            else "model_succeeded"
            if getattr(result.telemetry, "model_succeeded", False)
            and not getattr(result.telemetry, "model_failed", False)
            else "model_failed"
            if getattr(result.telemetry, "model_failed", False)
            and not getattr(result.telemetry, "model_succeeded", False)
            else "model_mixed"
        ),
        "notes": result.telemetry.notes,
    }

    # Bid
    bid_rows = []
    ranking_list = bid.get("ranking", []) or []
    rank_by_supplier = {supplier_id: idx + 1 for idx, supplier_id in enumerate(ranking_list)}
    for e in bid.get("evaluations", []):
        supplier_id = e.get("supplier_id")
        disqualification_reasons = e.get("disqualification_reasons")
        if disqualification_reasons is None:
            reasons_display = "Unavailable"
        elif isinstance(disqualification_reasons, list) and len(disqualification_reasons) == 0:
            reasons_display = "None"
        elif isinstance(disqualification_reasons, list):
            reasons_display = "; ".join(str(r) for r in disqualification_reasons)
        else:
            reasons_display = str(disqualification_reasons)

        # Ranking is provided at payload level as ordered eligible supplier IDs.
        derived_rank = rank_by_supplier.get(supplier_id)
        bid_rows.append(
            {
                "ranking": derived_rank
                if derived_rank is not None
                else ("Unranked" if e.get("eligible") is False else "Unavailable"),
                "supplier": e.get("supplier_name"),
                "supplier_id": supplier_id,
                "quoted_total": _display(e.get("quoted_total")),
                "evaluated_total": _display(e.get("evaluated_total")),
                "currency": e.get("currency"),
                "tax": _display(e.get("tax_cost", e.get("tax_amount"))),
                "freight": _display(e.get("freight_cost", e.get("freight_amount"))),
                "additional_scope": _display(
                    e.get("exclusions_cost", e.get("additional_scope_cost"))
                ),
                "eligible": e.get("eligible"),
                "ineligibility_reasons": reasons_display,
            }
        )
    line_rows = []
    for e in bid.get("evaluations", []):
        for li in e.get("line_items", []):
            line_rows.append(
                {
                    "supplier": e.get("supplier_name"),
                    "rfq_line": li.get("rfq_line_id"),
                    "quoted_qty": _display(li.get("quoted_quantity")),
                    "normalized_qty": _display(li.get("normalized_quantity")),
                    "unit_price": _display(li.get("unit_price")),
                    "line_total": _display(li.get("line_total")),
                    "included": li.get("included"),
                    "reason": li.get("reason"),
                }
            )
    bid_df = _df(bid_rows)
    line_df = _df(line_rows)
    chart_rows: list[dict[str, Any]] = []
    for r in bid_rows:
        quoted = _safe_float(r.get("quoted_total"))
        evaluated = _safe_float(r.get("evaluated_total"))
        # Exclude unavailable numeric values from chart; keep valid zero values.
        if evaluated is None:
            continue
        chart_rows.append(
            {
                "supplier": r.get("supplier"),
                "quoted_total": quoted,
                "evaluated_total": evaluated,
            }
        )
    chart_df = _df(chart_rows) if chart_rows else empty

    # Compliance
    comp_rows = []
    for report_item in comp.get("reports", []):
        for a in report_item.get("assessments", []):
            comp_rows.append(
                {
                    "supplier_id": report_item.get("supplier_id"),
                    "requirement": a.get("requirement_id"),
                    "mandatory": a.get("mandatory"),
                    "status": a.get("status"),
                    "expected": a.get("expected_value"),
                    "offered": a.get("offered_value"),
                    "rationale": a.get("rationale"),
                }
            )
    comp_df = _df(comp_rows)
    # Risk/schedule
    risk_rows = []
    for d in sched.get("deliveries", []):
        affected = d.get("affected_tasks")
        if "affected_tasks" not in d or affected is None:
            affected_display = "Unavailable"
        elif isinstance(affected, list) and len(affected) == 0:
            affected_display = "No affected tasks"
        elif isinstance(affected, list):
            affected_display = ", ".join(str(x) for x in affected)
        else:
            affected_display = str(affected)
        risk_rows.append(
            {
                "supplier": d.get("supplier_name"),
                "promised_date": _display(d.get("promised_date")),
                "required_date": _display(d.get("required_date")),
                "variance_days": _display(d.get("variance_days")),
                "late": d.get("late"),
                "downstream_impact_days": _display(d.get("downstream_impact_days")),
                "affected_tasks": affected_display,
            }
        )
    risk_df = _df(risk_rows)
    disc_rows = []
    if disc:
        query_category = (disc.get("query") or {}).get("category")
        for m in disc.get("assessments") or disc.get("matches", []):
            attrs = m.get("attributes") or {}
            # Map to actual ProductAlternative schema fields; do not fabricate missing values.
            name = m.get("description") or m.get("name") or m.get("manufacturer")
            category = m.get("category") or query_category or attrs.get("category")
            unit_price = m.get("reference_price", m.get("unit_price"))
            lead_time = m.get("lead_time_days", attrs.get("lead_time_days"))
            score = m.get("match_score", m.get("score"))
            disc_rows.append(
                {
                    "product_id": _display(m.get("product_id")),
                    "name": _display(name),
                    "manufacturer": _display(m.get("manufacturer")),
                    "category": _display(category),
                    "unit_price": _display(unit_price),
                    "currency": _display(m.get("currency")),
                    "lead_time_days": _display(lead_time),
                    "match_score": _display(score),
                    "suitability": m.get("suitability"),
                    "constraints": "\n".join(
                        f"{item['attribute']} {item['criterion']} ? {item['status']}"
                        for item in m.get("constraints", [])
                    ),
                    "evidence_ids": ", ".join(m.get("evidence_ids", [])),
                    "synthetic": m.get("synthetic"),
                }
            )
    disc_df = _df(disc_rows)
    risk_chart_rows: list[dict[str, Any]] = []
    for r in risk_rows:
        variance = _safe_float(r.get("variance_days"))
        # Exclude unavailable values from chart; keep valid zero.
        if variance is None:
            continue
        risk_chart_rows.append(
            {
                "supplier": r.get("supplier"),
                "variance_days": variance,
                "late": r.get("late"),
            }
        )
    risk_chart_df = _df(risk_chart_rows) if risk_chart_rows else empty

    # Evidence/review
    finding_rows = [
        {
            "finding_id": f.finding_id,
            "category": f.category,
            "status": f.status.value,
            "subject": f.subject_id,
            "confidence": f.confidence.score,
            "statement": f.statement,
            "evidence_ids": ", ".join(f.evidence_ids),
        }
        for f in result.findings
    ]
    mitigation_by_escalation = {
        item["escalation_id"]: item for item in result.payload.get("mitigations", [])
    }
    esc_rows = [
        {
            "escalation_id": e.escalation_id,
            "code": e.code.value,
            "severity": e.severity.value,
            "blocking": e.blocking,
            "subject": e.subject_id,
            "owner": e.suggested_owner,
            "supplier_id": mitigation_by_escalation.get(e.escalation_id, {}).get("supplier_id"),
            "finding_id": mitigation_by_escalation.get(e.escalation_id, {}).get("finding_id"),
            "corrective_action": mitigation_by_escalation.get(e.escalation_id, {}).get("action"),
            "message": e.message,
            "missing_evidence": "; ".join(e.missing_evidence),
            "evidence_ids": ", ".join(e.evidence_ids),
        }
        for e in result.escalations
    ]
    findings_df = _df(finding_rows)
    esc_df = _df(esc_rows)
    evidence_json = json.dumps(report.get("evidence_index", {}), indent=2, default=str)
    review_msg = "Select a decision and submit. Decisions are advisory and stored locally; no procurement transaction is executed."

    # Observability
    events = repo.get_events(result.run_id)
    timeline_rows = [
        {
            "event": e["event_id"],
            "agent": e["agent_name"],
            "status": e["status"],
            "latency_ms": _display(e.get("latency_ms")),
            "model": e.get("model") or "none (deterministic)",
            "model_calls": _display(e.get("model_calls")),
            "input_tokens": _display(e.get("input_tokens")),
            "output_tokens": _display(e.get("output_tokens")),
            "estimated_cost_usd": _display(e.get("estimated_cost_usd")),
            "findings": e.get("findings_count"),
            "escalations": e.get("escalations_count"),
            "summary": e.get("summary"),
        }
        for e in events
    ]
    timeline_df = _df(timeline_rows)
    runs = repo.list_runs(limit=25)
    history_df = _df(
        [
            {
                "run_id": r["run_id"],
                "status": r["status"],
                "recommendation": r.get("recommendation"),
                "supplier": r.get("recommended_supplier_id"),
                "synthetic": r.get("synthetic"),
                "latency_ms": _display(r.get("latency_ms")),
                "model_calls": _display(r.get("model_calls")),
                "created_at": r.get("created_at"),
            }
            for r in runs
        ]
    )
    obs_json = json.dumps(
        {"run_id": result.run_id, "telemetry": metrics, "events": events}, indent=2, default=str
    )

    report_json = json.dumps(report, indent=2, default=str)
    # also save report artifact
    try:
        s = out["settings"]
        artifact = Path(s.artifacts_dir) / f"assessment-{result.run_id}.json"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(report_json, encoding="utf-8")
        report_path_msg = f"Report exported to {artifact}"
    except Exception:
        report_path_msg = "Report shown below (file export unavailable)."

    return (
        summary,
        out.get("source_notice", ""),
        result.run_id,
        result.status.value,
        gov.get("recommendation", ""),
        gov.get("recommended_supplier_id", "") or "",
        json.dumps(metrics, indent=2),
        report_json,
        report_path_msg,
        bid_df,
        line_df,
        chart_df,
        "Quoted vs evaluated totals (from actual bid leveling output). Unavailable values are excluded from chart but remain visible in tables.",
        comp_df,
        risk_df,
        disc_df,
        risk_chart_df,
        "Delivery variance days by supplier (positive = late). Unavailable values are excluded from chart but remain visible in tables.",
        json.dumps([f.model_dump(mode="json") for f in result.findings], indent=2, default=str),
        json.dumps([e.model_dump(mode="json") for e in result.escalations], indent=2, default=str),
        evidence_json,
        review_msg,
        findings_df,
        esc_df,
        timeline_df,
        obs_json,
        history_df,
        report_path_msg,
    )


def _submit_review(
    run_id: str, decision: str, reviewer: str, rationale: str, settings: Settings | None = None
) -> str:
    if not (run_id or "").strip():
        return "No run selected."
    if not (reviewer or "").strip() or not (rationale or "").strip():
        return "Reviewer identity and rationale are required."
    _s, repo = _settings_repo(settings)
    try:
        record = repo.record_human_review(
            run_id.strip(),
            decision=decision,
            reviewer=reviewer.strip(),
            rationale=rationale.strip(),
        )
        return json.dumps(record, indent=2, default=str)
    except Exception as exc:
        return f"Review not recorded: {type(exc).__name__}: {exc}"


def _load_run_details(run_id: str, settings: Settings | None = None) -> tuple[str, pd.DataFrame]:
    _s, repo = _settings_repo(settings)
    run = repo.get_run((run_id or "").strip())
    if not run:
        return "Run not found.", _df([])
    events = repo.get_events(run_id.strip())
    return json.dumps(run, indent=2, default=str), _df(events)


def _run_evaluation(settings: Settings | None = None) -> tuple[str, pd.DataFrame]:
    report = run_heldout_evaluation(settings.datasets_dir if settings else None)
    rows = [
        {"scenario": scenario["id"], **check}
        for scenario in report["scenarios"]
        for check in scenario["checks"]
    ]
    summary = {name: report[name] for name in ("metrics", "targets", "failures", "latency_ms")}
    saved_report = Path("docs/evaluation-report.json")
    if saved_report.is_file():
        stored = json.loads(saved_report.read_text(encoding="utf-8"))
        if stored.get("fixture_sha256") == report["fixture_sha256"]:
            summary["regression_test_pass_rate"] = stored["metrics"].get(
                "regression_test_pass_rate"
            )
    return json.dumps(summary, indent=2), _df(rows)


def build_demo(settings: Settings | None = None) -> gr.Blocks:
    s, _repo = _settings_repo(settings)
    choices = _dataset_choices(s)
    default_ds = choices[0] if choices else "dc-electrical-01"

    with gr.Blocks(title="ProcureGuard AI - Procurement Reviewer") as demo:
        gr.Markdown(
            "# ProcureGuard AI\nRead-only evidence-backed procurement decision support. No purchase orders, payments, or vendor contact."
        )
        current_run_id = gr.State("")

        with gr.Tabs():
            with gr.Tab("Assessment"):
                gemini_status = (
                    "configured" if s.gemini_configured else "not configured (deterministic-only)"
                )
                gr.Markdown(
                    "### Run procurement assessment\n"
                    "- **Synthetic dataset:** labeled demo pack bundled in the repo (safe to run).\n"
                    "- **Custom procurement pack JSON:** provide a full, schema-valid procurement pack (RFQ/quotations/requirements/schedule as needed). Use this for an already structured case.\n"
                    "- **Document upload (supported path):** upload a procurement pack as PDF/CSV/XLSX/JSON/text. RFQ lines, prices, requirements, submittals, schedule tasks, and catalog entries are extracted with page/table/row evidence and reconciled into a validated pack. Missing or contradictory facts escalate instead of being invented.\n"
                    f"- **Gemini-assisted mode:** {gemini_status}. No credentials are shown."
                )
                with gr.Row():
                    dataset = gr.Dropdown(
                        choices=choices, value=default_ds, label="Synthetic dataset"
                    )
                    use_model = gr.Checkbox(
                        label="Use Gemini-assisted extraction (config-gated)",
                        value=False,
                    )
                    include_pd = gr.Checkbox(label="Include product discovery", value=False)
                with gr.Row():
                    pd_category = gr.Textbox(
                        label="Product discovery category (optional)", placeholder="ups"
                    )
                    pd_max = gr.Textbox(label="Max price (optional)", placeholder="45000")
                with gr.Row():
                    pd_required = gr.Textbox(
                        label="Mandatory attributes (JSON)", placeholder='{"rating_kva": ">=500"}'
                    )
                    pd_optional = gr.Textbox(
                        label="Optional attributes (JSON)", placeholder='{"efficiency": ">=95%"}'
                    )
                load_btn = gr.Button("Load dataset preview")
                dataset_preview = gr.Code(label="Dataset preview (synthetic)", language="json")
                notice = gr.Textbox(
                    label="Data/source notice", value=SYNTHETIC_NOTICE, interactive=False
                )
                custom_json = gr.Code(
                    label="Custom procurement pack JSON (optional, validated). Leave empty to use selected synthetic dataset.",
                    language="json",
                )
                upload = gr.File(
                    label="Upload procurement documents (PDF/CSV/XLSX/JSON/text). Extracted into a validated pack; incomplete packs are rejected.",
                    file_count="multiple",
                )
                preview_btn = gr.Button("Preview extraction / missing information")
                extraction_preview = gr.Code(
                    label="Extraction preview (status, issues, and missing information)",
                    language="json",
                )
                run_btn = gr.Button("Run LangGraph assessment", variant="primary")
                summary = gr.Textbox(label="Assessment summary", lines=8)
                with gr.Row():
                    status = gr.Textbox(label="Status")
                    recommendation = gr.Textbox(label="Recommendation")
                    recommended_supplier = gr.Textbox(label="Recommended supplier")
                with gr.Accordion("Execution metrics / telemetry (JSON)", open=False):
                    metrics = gr.Code(
                        label="Execution metrics / telemetry (actual)", language="json"
                    )
                with gr.Accordion("Structured assessment report (JSON)", open=False):
                    report_json = gr.Code(
                        label="Structured assessment report (JSON)", language="json"
                    )
                report_msg = gr.Textbox(label="Report export status", interactive=False)

            with gr.Tab("Bid Analysis"):
                gr.Markdown("### Supplier comparison (from actual bid leveling output)")
                bid_df = gr.Dataframe(label="Supplier evaluations", interactive=False)
                line_df = gr.Dataframe(label="Line-item normalization details", interactive=False)
                bid_chart = gr.BarPlot(
                    x="supplier",
                    y="evaluated_total",
                    title="Evaluated total by supplier",
                    label="Evaluated totals chart",
                )
                bid_chart_note = gr.Textbox(label="Chart note", interactive=False)

            with gr.Tab("Compliance & Risk"):
                gr.Markdown("### Compliance matrix and schedule risk")
                comp_df = gr.Dataframe(label="Requirement compliance matrix", interactive=False)
                risk_df = gr.Dataframe(label="Delivery / schedule risk", interactive=False)
                disc_df = gr.Dataframe(label="Catalog technical suitability", interactive=False)
                risk_chart = gr.BarPlot(
                    x="supplier",
                    y="variance_days",
                    title="Delivery variance days (positive = late)",
                    label="Schedule variance chart",
                )
                risk_note = gr.Textbox(label="Chart note", interactive=False)

            with gr.Tab("Evidence & Human Review"):
                gr.Markdown(
                    "### Evidence, escalations, and advisory human review (no transactions)"
                )
                findings_df = gr.Dataframe(label="Findings (evidence-linked)", interactive=False)
                esc_df = gr.Dataframe(
                    label="Escalations (blocking/non-blocking)", interactive=False
                )
                with gr.Accordion("Findings JSON (full)", open=False):
                    findings_json = gr.Code(label="Findings JSON", language="json")
                with gr.Accordion("Escalations JSON (full)", open=False):
                    esc_json = gr.Code(label="Escalations JSON", language="json")
                with gr.Accordion("Evidence index JSON (full)", open=False):
                    evidence_json = gr.Code(
                        label="Evidence index (from assessed pack)", language="json"
                    )
                gr.Markdown("#### Record advisory human review decision")
                with gr.Row():
                    decision = gr.Dropdown(
                        choices=[
                            "accept_recommendation",
                            "reject_recommendation",
                            "request_more_information",
                        ],
                        value="request_more_information",
                        label="Decision",
                    )
                    reviewer = gr.Textbox(label="Reviewer identity")
                rationale = gr.Textbox(label="Rationale / notes", lines=3)
                review_btn = gr.Button("Record advisory review")
                review_msg = gr.Textbox(label="Review status", lines=4)

            with gr.Tab("Agent Observability"):
                gr.Markdown("### Persisted run history and execution telemetry")
                history_df = gr.Dataframe(label="Recent runs (persisted)", interactive=False)
                run_lookup = gr.Textbox(label="Run ID to inspect")
                load_run_btn = gr.Button("Load run details")
                with gr.Accordion("Run details / result JSON", open=False):
                    run_details = gr.Code(label="Run details / result JSON", language="json")
                timeline_df = gr.Dataframe(
                    label="Agent execution timeline/events", interactive=False
                )
                with gr.Accordion("Selected run telemetry JSON", open=False):
                    obs_json = gr.Code(label="Selected run telemetry", language="json")

            with gr.Tab("Evaluation"):
                gr.Markdown(
                    "### Real deterministic evaluation scenarios\nRuns actual workflow/services. No real-world accuracy benchmark is fabricated."
                )
                eval_btn = gr.Button("Run evaluation suite")
                eval_summary = gr.Code(label="Evaluation summary", language="json")
                eval_df = gr.Dataframe(label="Scenario results", interactive=False)

        # Wiring
        load_btn.click(
            fn=lambda ds: _load_dataset_preview(ds, s),
            inputs=[dataset],
            outputs=[dataset_preview, notice],
        )

        preview_btn.click(
            fn=lambda up: preview_uploaded_documents(up, s),
            inputs=[upload],
            outputs=[extraction_preview, notice],
        )

        run_btn.click(
            fn=lambda ds, cj, up, um, ipd, cat, mp, required, optional: _render(
                run_ui_assessment(
                    ds,
                    cj,
                    up,
                    um,
                    ipd,
                    cat,
                    mp,
                    settings=s,
                    required_attributes=required,
                    optional_attributes=optional,
                )
            ),
            inputs=[
                dataset,
                custom_json,
                upload,
                use_model,
                include_pd,
                pd_category,
                pd_max,
                pd_required,
                pd_optional,
            ],
            outputs=[
                summary,
                notice,
                current_run_id,
                status,
                recommendation,
                recommended_supplier,
                metrics,
                report_json,
                report_msg,
                bid_df,
                line_df,
                bid_chart,
                bid_chart_note,
                comp_df,
                risk_df,
                disc_df,
                risk_chart,
                risk_note,
                findings_json,
                esc_json,
                evidence_json,
                review_msg,
                findings_df,
                esc_df,
                timeline_df,
                obs_json,
                history_df,
                report_msg,
            ],
        )

        review_btn.click(
            fn=lambda rid, dec, rev, rat: _submit_review(rid, dec, rev, rat, s),
            inputs=[current_run_id, decision, reviewer, rationale],
            outputs=[review_msg],
        )
        load_run_btn.click(
            fn=lambda rid: _load_run_details(rid, s),
            inputs=[run_lookup],
            outputs=[run_details, timeline_df],
        )
        eval_btn.click(fn=lambda: _run_evaluation(s), outputs=[eval_summary, eval_df])

    return demo


def main() -> None:
    s = get_settings()
    demo = build_demo(s)
    demo.launch(server_name=s.host, server_port=7860, share=False, show_error=True)


if __name__ == "__main__":
    main()
