"""End-to-end integration test for demo pipeline, HTML dashboard rendering, and digest formatting."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from config.settings import Settings
from src.ingest.demo_data import generate_demo_dataset
from src.main import run_analytics_and_render
from src.render.notify import format_digest_text


def test_end_to_end_demo_pipeline_and_html_dashboard(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        site_dir=tmp_path / "site",
        min_breadth_universe_size=1500,
    )
    as_of = generate_demo_dataset(settings, num_trading_days=140, end_date=dt.date(2026, 12, 4))
    report_path = run_analytics_and_render(
        settings,
        target_date=as_of,
        is_prelim=False,
        run_mode="demo",
    )

    assert report_path.exists()
    assert (settings.daily_breadth_csv_path).exists()
    assert (settings.site_dir / "index.html").exists()
    assert (settings.site_dir / "summary.json").exists()
    assert (settings.site_dir / "history.json").exists()

    html = report_path.read_text(encoding="utf-8")
    for required_fragment in (
        "Section 1",
        "Section 2",
        "Section 3",
        "Section 4",
        "Section 5",
        "動力股佔比",
        "滲透率%",
        "季度 MEDIAN",
        "股票總數",
        "Semiconductors",
        "Biotech &amp; Pharma",
        "Plotly.newPlot",
    ):
        assert required_fragment in html, f"Missing expected dashboard section/content: {required_fragment}"

    summary = json.loads((settings.site_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["date"] == as_of.isoformat()
    assert summary["market"]["breadth_universe_n"] >= 1500
    assert summary["industry_summary"]["eligible_count"] >= 30
    assert summary["industry_summary"]["correlation_r"] is not None

    digest = format_digest_text(summary, dashboard_url="https://example.github.io/market-monitor/")
    assert "US Market Monitor" in digest
    assert "4% Pulse:" in digest
    assert "Dashboard: https://example.github.io/market-monitor/" in digest
