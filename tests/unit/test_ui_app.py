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
