"""Regression tests for Gradio UI rendering with nullable values."""

from __future__ import annotations

import json

import pandas as pd

from procureguard.ui.app import _render, run_ui_assessment


def _assert_render_outputs(outputs: tuple) -> None:
    # _render returns 28 outputs (see app wiring)
    assert isinstance(outputs, tuple)
    assert len(outputs) == 28
    (
        summary,
        notice,
        run_id,
        status,
        recommendation,
        recommended_supplier,
        metrics_json,
        report_json,
        report_msg,
        bid_df,
        line_df,
        bid_chart_df,
        bid_chart_note,
        comp_df,
        risk_df,
        disc_df,
        risk_chart_df,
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
        report_msg2,
    ) = outputs

    assert isinstance(summary, str) and run_id
    assert isinstance(notice, str)
    assert isinstance(status, str)
    assert isinstance(recommendation, str)
    assert isinstance(recommended_supplier, str)
    metrics = json.loads(metrics_json)
    assert isinstance(metrics, dict)
    report = json.loads(report_json)
    assert isinstance(report, dict)
    json.loads(findings_json)
    json.loads(esc_json)
    json.loads(evidence_json)
    json.loads(obs_json)

    for df in [
        bid_df,
        line_df,
        bid_chart_df,
        comp_df,
        risk_df,
        disc_df,
        risk_chart_df,
        findings_df,
        esc_df,
        timeline_df,
        history_df,
    ]:
        assert isinstance(df, pd.DataFrame)

    assert isinstance(report_msg, str) and report_msg
    assert isinstance(review_msg, str)
    assert isinstance(bid_chart_note, str)
    assert isinstance(risk_note, str)
    assert isinstance(report_msg2, str)


def test_render_handles_nullable_pricing_and_renders_all_outputs() -> None:
    """Synthetic pack includes Beacon with missing pricing (None quoted/evaluated totals)."""
    out = run_ui_assessment(
        dataset_id="dc-electrical-01",
        custom_json="",
        uploaded_files=None,
        use_model=False,
        include_product_discovery=False,
        product_category="",
        max_price="",
    )
    assert out["ok"] is True
    result = out["result"]
    assert result.payload["governance"]["recommended_supplier_id"] == "SUP-COBALT"

    outputs = _render(out)
    _assert_render_outputs(outputs)

    bid_df = outputs[9]
    # Incomplete supplier record (Beacon) must remain visible
    assert bid_df["supplier"].astype(str).str.contains("Beacon", case=False).any()
    beacon = bid_df[bid_df["supplier"].astype(str).str.contains("Beacon", case=False)].iloc[0]
    # Missing quoted_total preserved as unavailable (not zero). Evaluated/other values remain visible.
    assert beacon["quoted_total"] in (None, "Unavailable", "N/A") or pd.isna(beacon["quoted_total"])
    assert str(beacon["quoted_total"]) not in ("0", "0.0", "0.00")
    # Beacon is ineligible/missing-price but still visible in table
    assert str(beacon["eligible"]).lower() in ("false", "0")

    chart_df = outputs[11]
    # Chart must not fabricate missing quoted totals as zero.
    # Beacon has missing quoted_total but has evaluated_total; if included, quoted must remain missing.
    if (
        not chart_df.empty
        and chart_df["supplier"].astype(str).str.contains("Beacon", case=False).any()
    ):
        brow = chart_df[chart_df["supplier"].astype(str).str.contains("Beacon", case=False)].iloc[0]
        assert pd.isna(brow["quoted_total"]) or brow["quoted_total"] is None
        assert float(brow["evaluated_total"]) == 500860.00
    # Valid numeric evaluated totals remain present; valid zeros would also be kept.
    assert not chart_df.empty
    assert chart_df["evaluated_total"].notna().all()


def test_render_with_product_discovery_enabled_ups_max_price() -> None:
    """Assessment callback renders when product discovery is enabled (UPS, max 45000)."""
    out = run_ui_assessment(
        dataset_id="dc-electrical-01",
        custom_json="",
        uploaded_files=None,
        use_model=False,
        include_product_discovery=True,
        product_category="UPS",
        max_price="45000",
    )
    assert out["ok"] is True
    outputs = _render(out)
    _assert_render_outputs(outputs)
    disc_df = outputs[15]
    assert isinstance(disc_df, pd.DataFrame)
    # If matches exist, rendered table must not fabricate values; nullable fields may be None.
    if not disc_df.empty:
        # Category/price columns may be named differently by schema mapping; validate only when present and non-null.
        if "category" in disc_df.columns:
            cats = disc_df["category"].dropna().astype(str).str.lower()
            if not cats.empty:
                assert (cats == "ups").all()
        for col in ["unit_price", "reference_price"]:
            if col in disc_df.columns:
                prices = pd.to_numeric(disc_df[col], errors="coerce").dropna()
                if not prices.empty:
                    assert (prices <= 45000).all()


def test_render_with_product_discovery_disabled() -> None:
    out = run_ui_assessment(
        dataset_id="dc-electrical-01",
        custom_json="",
        uploaded_files=None,
        use_model=False,
        include_product_discovery=False,
        product_category="UPS",
        max_price="45000",
    )
    assert out["ok"] is True
    outputs = _render(out)
    _assert_render_outputs(outputs)
    disc_df = outputs[15]
    assert disc_df.empty


def test_bid_ranking_and_ineligibility_reason_mappings() -> None:
    """UI maps actual bid-leveling payload fields (ranking list + disqualification_reasons)."""
    out = run_ui_assessment("dc-electrical-01", "", None, False, False, "", "")
    assert out["ok"] is True
    outputs = _render(out)
    bid_df = outputs[9]
    by_id = {row["supplier_id"]: row for row in bid_df.to_dict("records")}

    # Eligible ranked suppliers get actual ranking positions from payload.ranking.
    assert by_id["SUP-ATLAS"]["ranking"] == 1
    assert by_id["SUP-COBALT"]["ranking"] == 2
    assert by_id["SUP-ATLAS"]["ineligibility_reasons"] == "None"
    assert by_id["SUP-COBALT"]["ineligibility_reasons"] == "None"

    # Ineligible supplier shows actual disqualification reason and is not assigned a fake rank.
    beacon = by_id["SUP-BEACON"]
    assert beacon["ranking"] in ("Unranked", "N/A", "Unavailable")
    assert "no unit price" in str(beacon["ineligibility_reasons"]).lower()
    assert beacon["ineligibility_reasons"] not in ("", "None")


def test_product_discovery_field_mappings_and_missing_values() -> None:
    """Product discovery maps actual ProductAlternative schema fields."""
    out = run_ui_assessment("dc-electrical-01", "", None, False, True, "UPS", "45000")
    assert out["ok"] is True
    outputs = _render(out)
    disc_df = outputs[15]
    assert not disc_df.empty
    row = disc_df.iloc[0].to_dict()

    # Mapped from actual payload fields.
    assert row["product_id"] == "SYN-UPS-500A"
    assert "500 kva" in str(row["name"]).lower()  # description
    assert str(row["manufacturer"]).lower().startswith("ampereworks")
    assert str(row["category"]).lower() == "ups"  # from query category
    assert float(row["unit_price"]) == 43800.0  # reference_price
    assert str(row["currency"]) == "USD"
    assert float(row["match_score"]) == 1.0
    assert str(row["synthetic"]).lower() in ("true", "1")

    # Lead time is genuinely missing in schema/payload -> unavailable, not fabricated.
    assert row["lead_time_days"] in (None, "Unavailable", "N/A")


def test_schedule_affected_tasks_empty_vs_missing_and_zero_distinct() -> None:
    out = run_ui_assessment("dc-electrical-01", "", None, False, False, "", "")
    assert out["ok"] is True
    outputs = _render(out)
    risk_df = outputs[14]
    rows = {str(r["supplier"]): r for r in risk_df.to_dict("records")}
    # COBALT has empty affected_tasks list in actual payload.
    cobalt = rows["Cobalt Electric Supply (Synthetic)"]
    assert cobalt["affected_tasks"] == "No affected tasks"

    # Atlas has known affected tasks.
    atlas = rows["Atlas Grid Systems (Synthetic)"]
    assert "T-COMMISSION" in str(atlas["affected_tasks"])

    # Missing-vs-zero sanity: _display/_safe_float keep valid zero distinct.
    from procureguard.ui.app import _display, _safe_float

    assert _display(0) == 0
    assert _display(0.0) == 0.0
    assert _display(None) == "Unavailable"
    assert _safe_float(0) == 0.0
    assert _safe_float("0") == 0.0
    assert _safe_float(None) is None
