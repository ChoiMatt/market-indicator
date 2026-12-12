"""End-to-end integration test for demo pipeline, HTML dashboard rendering, and digest formatting."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

from config.settings import Settings
from src.ingest.demo_data import generate_demo_dataset
from src.main import run_analytics_and_render
from src.render.html_report import _breadth_row_view, _fmt_num, _fmt_pct_ratio, _sign_cls
from src.render.notify import format_digest_text


def test_formatting_avoids_signed_zero_and_red_1_00_ratio() -> None:
    assert _fmt_pct_ratio(-0.0002) == "0.0%"
    assert _fmt_pct_ratio(0.0002) == "0.0%"
    assert _sign_cls(-0.0002, digits=1, is_pct_ratio=True) == "muted"
    assert _fmt_num(-0.001, digits=2, signed=True) == "0.00"

    row = _breadth_row_view(
        {
            "date": dt.date(2026, 10, 12),
            "sp500_close": 7807.24,
            "sp500_chg_pct": -0.06,
            "up_4pct": 45,
            "dn_4pct": 202,
            "ratio_10d": 0.996,  # Rounds to 1.00 -> should not be red-highlighted
            "pct_above_20d": 44.3,
            "pct_above_50d": 30.9,
            "spy_atr_ext": 2.09,
            "qqq_atr_ext": 2.00,
            "mlt_n": 297,
            "mom_universe_n": 2590,
            "mli_pct": 11.5,
            "breadth_universe_n": 2295,
        }
    )
    assert row["ratio_10d_fmt"] == "1.00"
    assert row["ratio_10d_cls"] == ""
    # 44.3 - 30.9 = +13.4 (>= +8 -> surge highlight)
    assert row["breadth_spread_fmt"] == "+13.4"
    assert row["breadth_spread_cls"] == "cf-spread-surge"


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
        "applyChartTheme",
        "lift-baseline-tick",
        'id="dateArchive"',
        "loadArchiveDates",
        "archiveBanner",
        'value="Broad Leader"',
        'value="Lagging Industry"',
        "Sector Swing Radar",
        'id="swingRadarTable"',
        "XLK",
    ):
        assert required_fragment in html, f"Missing expected dashboard section/content: {required_fragment}"
    assert ">-0.0%<" not in html
    assert ">+0.0%<" not in html

    summary = json.loads((settings.site_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["date"] == as_of.isoformat()
    assert summary["market"]["breadth_universe_n"] >= 1500
    assert summary["market"]["breadth_spread"] is not None
    assert summary["swing_radar"] is not None
    assert len(summary["swing_radar"]["sectors"]) >= 1
    assert summary["industry_summary"]["eligible_count"] >= 30
    assert summary["industry_summary"]["correlation_r"] is not None

    digest = format_digest_text(summary, dashboard_url="https://example.github.io/market-monitor/")
    assert "US Market Monitor" in digest
    assert "4% Pulse:" in digest
    assert "Dashboard: https://example.github.io/market-monitor/" in digest


def test_archive_sync_survives_ephemeral_site_wipe_and_multi_day_render(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        site_dir=tmp_path / "site",
        min_breadth_universe_size=1500,
    )
    as_of = generate_demo_dataset(settings, num_trading_days=140, end_date=dt.date(2026, 12, 4))

    # Render 3 recent sessions into data/outputs/reports/ and site/
    run_analytics_and_render(
        settings,
        target_date=as_of,
        is_prelim=False,
        run_mode="render",
        render_history=3,
    )
    hist_1 = json.loads((settings.site_dir / "history.json").read_text(encoding="utf-8"))
    assert len(hist_1["dates"]) == 3
    assert hist_1["latest"] == "2026-12-04"
    for d_str in hist_1["dates"]:
        assert (settings.site_dir / d_str / "index.html").exists()
        assert (settings.site_dir / d_str / "summary.json").exists()

    # Simulate an ephemeral GitHub Actions runner where `site/` starts completely empty
    shutil.rmtree(settings.site_dir)
    assert not settings.site_dir.exists()

    # Re-render only latest day (render_history=1); ALL archived dates must be synced back into site/
    run_analytics_and_render(
        settings,
        target_date=as_of,
        is_prelim=False,
        run_mode="eod",
        render_history=1,
    )
    hist_2 = json.loads((settings.site_dir / "history.json").read_text(encoding="utf-8"))
    assert hist_2["dates"] == hist_1["dates"]
    for d_str in hist_2["dates"]:
        assert (settings.site_dir / d_str / "index.html").exists()
    # Every option in the latest HTML's date switcher lists all 3 archived dates
    latest_html = (settings.site_dir / "index.html").read_text(encoding="utf-8")
    for d_str in hist_2["dates"]:
        assert f'value="{d_str}"' in latest_html
