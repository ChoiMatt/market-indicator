"""Jinja2 HTML dashboard renderer, summary.json generator, and GitHub Pages publisher."""

from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
from pathlib import Path
from typing import Any

import jinja2
import plotly.offline
import polars as pl

from config.settings import Settings
from src.analytics.breadth import MliPercentileBands
from src.analytics.industry import IndustrySnapshot
from src.analytics.swing_radar import SectorSwingRadarSnapshot
from src.render.charts import (
    build_mli_chart_html,
    build_pulse_chart_html,
    build_rotation_scatter_html,
)

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _fmt_num(val: float | None, digits: int = 2, suffix: str = "", signed: bool = False) -> str:
    if val is None:
        return "—"
    rounded = round(float(val), digits)
    if rounded == 0.0:
        # Avoid misleading signed zero like "-0.00" or "+0.00"
        return f"{0.0:,.{digits}f}{suffix}"
    sign = "+" if signed else ""
    return f"{rounded:{sign},.{digits}f}{suffix}"


def _fmt_pct_ratio(val: float | None, digits: int = 1, signed: bool = True) -> str:
    """Format a decimal return (e.g., 0.123 -> +12.3%), normalizing near-zero to unsigned 0.0%."""
    if val is None:
        return "—"
    pct = round(float(val) * 100.0, digits)
    if pct == 0.0:
        return f"{0.0:.{digits}f}%"
    sign = "+" if signed else ""
    return f"{pct:{sign}.{digits}f}%"


def _sign_cls(val: float | None, *, digits: int = 2, is_pct_ratio: bool = False) -> str:
    if val is None:
        return "muted"
    scaled = float(val) * 100.0 if is_pct_ratio else float(val)
    rounded = round(scaled, digits)
    if rounded == 0.0:
        return "muted"
    return "pos" if rounded > 0 else "neg"


def _archetype_pill_cls(archetype: str) -> str:
    mapping = {
        "True Broad Leader": "pill-leader",
        "Broad Leader": "pill-leader",
        "Narrow-Breadth Trap": "pill-trap",
        "Defensive Illusion": "pill-defensive",
        "Fading Leader": "pill-fading",
        "Lagging Industry": "pill-fading",
        "Early Turnaround": "pill-turnaround",
    }
    return mapping.get(archetype, "pill-neutral")


def _breadth_row_view(row: dict[str, Any]) -> dict[str, Any]:
    up = int(row.get("up_4pct") or 0)
    dn = int(row.get("dn_4pct") or 0)

    # UP 4% / DN 4%: dark highlight when >= 300; light highlight when < 300 on dominating side
    if up >= 300:
        up_cls = "cf-up-dark"
    elif up > dn:
        up_cls = "cf-up-light"
    else:
        up_cls = ""

    if dn >= 300:
        dn_cls = "cf-dn-dark"
    elif dn > up:
        dn_cls = "cf-dn-light"
    else:
        dn_cls = ""

    ratio = row.get("ratio_10d")
    ratio_cls = "cf-warn-red" if (ratio is not None and round(float(ratio), 2) < 1.0) else ""

    p20 = row.get("pct_above_20d")
    if p20 is None:
        p20_cls = ""
    elif p20 <= 10.0:
        p20_cls = "cf-ext-low"
    elif p20 <= 30.0:
        p20_cls = "cf-low"
    elif p20 >= 90.0:
        p20_cls = "cf-ext-high"
    elif p20 >= 70.0:
        p20_cls = "cf-high"
    else:
        p20_cls = ""

    p50 = row.get("pct_above_50d")
    if p50 is None:
        p50_cls = ""
    elif p50 <= 20.0:
        p50_cls = "cf-ext-low"
    elif p50 <= 30.0:
        p50_cls = "cf-low"
    elif p50 >= 80.0:
        p50_cls = "cf-ext-high"
    elif p50 >= 70.0:
        p50_cls = "cf-high"
    else:
        p50_cls = ""

    b_spread = row.get("breadth_spread")
    if b_spread is None and p20 is not None and p50 is not None:
        b_spread = float(p20) - float(p50)
    if b_spread is None:
        spread_cls = ""
    elif float(b_spread) <= -8.0:
        spread_cls = "cf-spread-pullback"
    elif float(b_spread) >= 8.0:
        spread_cls = "cf-spread-surge"
    else:
        spread_cls = ""

    def _atr_cls(v: float | None) -> str:
        if v is None:
            return ""
        if v >= 5.0:
            return "cf-atr-over"
        if v <= -5.0:
            return "cf-atr-under"
        if v >= 4.0:
            return "cf-high"
        if v <= -4.0:
            return "cf-low"
        return ""

    spy_atr = row.get("spy_atr_ext")
    qqq_atr = row.get("qqq_atr_ext")
    sp_chg = row.get("sp500_chg_pct")
    date_obj = row["date"]
    date_str = date_obj.isoformat() if isinstance(date_obj, dt.date) else str(date_obj)

    return {
        "date": date_str,
        "sp500_close_fmt": _fmt_num(row.get("sp500_close"), 2),
        "sp500_chg_fmt": _fmt_num(sp_chg, 2, "%", signed=True),
        "sp500_chg_cls": _sign_cls(sp_chg),
        "sp500_is_proxy": bool(row.get("sp500_is_proxy", False)),
        "up_4pct": up,
        "up_4pct_cls": up_cls,
        "dn_4pct": dn,
        "dn_4pct_cls": dn_cls,
        "ratio_10d_fmt": _fmt_num(ratio, 2),
        "ratio_10d_cls": ratio_cls,
        "pct_20d_fmt": _fmt_num(p20, 1, "%"),
        "pct_20d_cls": p20_cls,
        "pct_50d_fmt": _fmt_num(p50, 1, "%"),
        "pct_50d_cls": p50_cls,
        "breadth_spread_fmt": _fmt_num(b_spread, 1, signed=True),
        "breadth_spread_cls": spread_cls,
        "spy_atr_fmt": _fmt_num(spy_atr, 2, signed=True),
        "spy_atr_cls": _atr_cls(spy_atr),
        "qqq_atr_fmt": _fmt_num(qqq_atr, 2, signed=True),
        "qqq_atr_cls": _atr_cls(qqq_atr),
        "mlt_n_fmt": f"{int(row['mlt_n']):,}" if row.get("mlt_n") is not None else "—",
        "mom_n_fmt": f"{int(row['mom_universe_n']):,}" if row.get("mom_universe_n") is not None else "—",
        "mli_pct_fmt": _fmt_num(row.get("mli_pct"), 1, "%"),
        "breadth_n_fmt": f"{int(row['breadth_universe_n']):,}" if row.get("breadth_universe_n") is not None else "—",
    }


def _describe_mli_regime(mli_pct: float | None, bands: MliPercentileBands) -> str:
    if mli_pct is None:
        return "Warm-up (<63d)"
    if mli_pct <= bands.p05:
        return "Extreme Washout (<=P5)"
    if mli_pct <= bands.p10:
        return "Oversold Zone (<=P10)"
    if mli_pct < bands.p50:
        return "Below Median"
    if mli_pct < bands.p90:
        return "Healthy Uptrend"
    if mli_pct < bands.p95:
        return "Extended (P90-P95)"
    return "Euphoria (>=P95)"


def _format_level_row(rec: dict[str, Any], max_lift: float) -> dict[str, Any]:
    lift = float(rec.get("lift") or 0.0)
    z = float(rec.get("z_score") or 0.0)
    q = float(rec.get("q_value_fdr") if rec.get("q_value_fdr") is not None else 1.0)
    streak = int(rec.get("streak_days") or 0)
    tier = str(rec.get("tier") or "neutral")
    arch = str(rec.get("archetype") or "Neutral")

    if q < 0.05 and abs(z) > 1.96:
        stars = "**"
    elif abs(z) > 1.96:
        stars = "*"
    else:
        stars = ""

    scale_max = max(max_lift, 2.0)
    bar_pct = min(100.0, (lift / scale_max) * 100.0)
    baseline_tick_pct = round(min(100.0, (1.0 / scale_max) * 100.0), 1)
    bar_color = "#16a34a" if tier == "strong" else ("#dc2626" if tier == "weak" else "#64748b")

    if streak > 0:
        streak_fmt, streak_cls = f"+{streak}d", "pos"
    elif streak < 0:
        streak_fmt, streak_cls = f"{streak}d", "neg"
    else:
        streak_fmt, streak_cls = "—", "muted"

    return {
        "industry": rec["industry"],
        "sector": rec.get("sector") or "",
        "base_n": int(rec["base_n"]),
        "mlt_n": int(rec["mlt_n"]),
        "penetration_fmt": _fmt_num(rec.get("penetration_pct"), 1, "%"),
        "lift_fmt": f"{lift:.2f}x",
        "lift_bar_pct": round(bar_pct, 1),
        "lift_baseline_pct": baseline_tick_pct,
        "lift_bar_color": bar_color,
        "z_fmt": f"{z:+.2f}",
        "z_cls": "pos" if z > 1.96 else ("neg" if z < -1.96 else "muted"),
        "sig_stars": stars,
        "streak_fmt": streak_fmt,
        "streak_cls": streak_cls,
        "med_63d_fmt": _fmt_pct_ratio(rec.get("med_63d")),
        "med_63d_cls": _sign_cls(rec.get("med_63d"), digits=1, is_pct_ratio=True),
        "delta_lift_fmt": _fmt_num(rec.get("delta_lift"), 2, signed=True),
        "delta_lift_cls": _sign_cls(rec.get("delta_lift"), digits=2),
        "pace_fmt": _fmt_pct_ratio(rec.get("pace")),
        "pace_cls": _sign_cls(rec.get("pace"), digits=1, is_pct_ratio=True),
        "archetype": arch,
        "archetype_cls": _archetype_pill_cls(arch),
    }


def _format_direction_row(rec: dict[str, Any]) -> dict[str, Any]:
    arch = str(rec.get("archetype") or "Neutral")
    l_prev = float(rec.get("lift_21d_ago_fixed") or 0.0)
    l_now = float(rec.get("lift_today_fixed") or 0.0)
    return {
        "industry": rec["industry"],
        "fixed_base_n": int(rec["fixed_base_n"]),
        "lift_transition_fmt": f"{l_prev:.2f}x → {l_now:.2f}x",
        "delta_lift_fmt": _fmt_num(rec.get("delta_lift"), 2, signed=True),
        "med_5d_fmt": _fmt_pct_ratio(rec.get("med_5d")),
        "med_5d_cls": _sign_cls(rec.get("med_5d"), digits=1, is_pct_ratio=True),
        "med_21d_fmt": _fmt_pct_ratio(rec.get("med_21d")),
        "med_21d_cls": _sign_cls(rec.get("med_21d"), digits=1, is_pct_ratio=True),
        "med_63d_fmt": _fmt_pct_ratio(rec.get("med_63d")),
        "med_63d_cls": _sign_cls(rec.get("med_63d"), digits=1, is_pct_ratio=True),
        "pace_fmt": _fmt_pct_ratio(rec.get("pace")),
        "pace_cls": _sign_cls(rec.get("pace"), digits=1, is_pct_ratio=True),
        "archetype": arch,
        "archetype_cls": _archetype_pill_cls(arch),
    }


def _swing_signal_pill_cls(signal_tag: str) -> str:
    if signal_tag.startswith("BUY:"):
        return "pill-buy"
    if signal_tag.startswith("WATCH:"):
        return "pill-watch"
    if signal_tag.startswith("AVOID:"):
        return "pill-avoid"
    if signal_tag.startswith("CAUTION:"):
        return "pill-caution"
    return "pill-neutral"


def _format_swing_radar_view(radar: SectorSwingRadarSnapshot | None) -> dict[str, Any] | None:
    if radar is None or not radar.rows:
        return None
    rows_view: list[dict[str, Any]] = []
    for r in radar.rows:
        rows_view.append(
            {
                "sector": r.sector,
                "etf": r.etf,
                "base_n": r.base_n,
                "lift_fmt": f"{r.lift:.2f}x",
                "med_63d_fmt": _fmt_pct_ratio(r.med_63d),
                "med_63d_cls": _sign_cls(r.med_63d, digits=1, is_pct_ratio=True),
                "pace_fmt": _fmt_pct_ratio(r.pace),
                "pace_cls": _sign_cls(r.pace, digits=1, is_pct_ratio=True),
                "sec_pct_20d_fmt": _fmt_num(r.sec_pct_20d, 1, "%"),
                "sec_spread_fmt": _fmt_num(r.sec_breadth_spread, 1, signed=True),
                "sec_spread_cls": _sign_cls(r.sec_breadth_spread, digits=1),
                "archetype": r.archetype,
                "archetype_cls": _archetype_pill_cls(r.archetype),
                "signal_tag": r.signal_tag,
                "signal_cls": _swing_signal_pill_cls(r.signal_tag),
                "signal_note": r.signal_note,
                "is_actionable": r.signal_tag.startswith(("BUY:", "WATCH:")),
                "stock_candidates": [
                    {
                        "symbol": s.symbol,
                        "close_fmt": f"${s.close:.2f}",
                        "pace_fmt": _fmt_pct_ratio(s.stock_pace),
                        "ret_21d_fmt": _fmt_pct_ratio(s.ret_21d),
                    }
                    for s in r.stock_candidates
                ],
            }
        )
    return {
        "regime_code": radar.market_regime_code,
        "regime_label": radar.market_regime_label,
        "regime_guidance": radar.market_regime_guidance,
        "regime_tone": radar.market_regime_tone,
        "breadth_spread_fmt": _fmt_num(radar.breadth_spread, 1, signed=True),
        "active_buys": [
            {"etf": r.etf, "sector": r.sector, "signal": r.signal_tag, "pace_fmt": _fmt_pct_ratio(r.pace)}
            for r in radar.active_buy_rows
        ],
        "watches": [
            {"etf": r.etf, "sector": r.sector, "signal": r.signal_tag, "pace_fmt": _fmt_pct_ratio(r.pace)}
            for r in radar.watch_rows
        ],
        "caution_avoids": [
            {"etf": r.etf, "sector": r.sector, "signal": r.signal_tag}
            for r in radar.caution_avoid_rows
        ],
        "rows": rows_view,
    }


def list_archived_report_dates(
    reports_dir: Path,
    *,
    include_date: dt.date | None = None,
) -> list[str]:
    """Return sorted (newest-first) archived `YYYY-MM-DD` report dates."""
    dates: set[str] = set()
    if reports_dir.exists():
        for p in reports_dir.iterdir():
            if p.is_dir() and len(p.name) == 10 and (p / "index.html").exists():
                dates.add(p.name)
    if include_date is not None:
        dates.add(include_date.isoformat())
    return sorted(dates, reverse=True)


def render_dashboard_html(
    daily_breadth_df: pl.DataFrame,
    bands: MliPercentileBands,
    snapshot: IndustrySnapshot,
    *,
    swing_radar: SectorSwingRadarSnapshot | None = None,
    settings: Settings | None = None,
    is_prelim: bool = False,
    run_mode: str = "eod",
    table_days: int = 42,
    top_n_rotation: int = 10,
    available_dates: list[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Render the self-contained HTML dashboard and machine-readable `summary.json` payload."""
    cfg = settings or Settings()
    sorted_breadth = daily_breadth_df.sort("date")
    recent_breadth = sorted_breadth.tail(table_days).reverse()
    breadth_views = [_breadth_row_view(r) for r in recent_breadth.to_dicts()]

    latest_raw = sorted_breadth.filter(pl.col("date") == snapshot.date)
    latest_dict = (
        latest_raw.to_dicts()[0]
        if not latest_raw.is_empty()
        else sorted_breadth.tail(1).to_dicts()[0]
    )
    latest_view = _breadth_row_view(latest_dict)

    level_dicts = snapshot.level_table.to_dicts() if not snapshot.level_table.is_empty() else []
    max_lift = max((float(r.get("lift") or 0.0) for r in level_dicts), default=2.5)
    strong_rows = [_format_level_row(r, max_lift) for r in level_dicts if r.get("tier") == "strong"]
    neutral_rows = [_format_level_row(r, max_lift) for r in level_dicts if r.get("tier") == "neutral"]
    weak_rows = [_format_level_row(r, max_lift) for r in level_dicts if r.get("tier") == "weak"]
    level_tiers = [
        ("strong", "Tier 1 · Statistically Strong (z > +1.96, sorted by lift ↓)", strong_rows),
        ("neutral", "Tier 2 · Noise Band (-1.96 <= z <= +1.96, sorted by lift ↓)", neutral_rows),
        ("weak", "Tier 3 · Statistically Weak (z < -1.96, sorted by lift ↑)", weak_rows),
    ]

    dir_dicts = snapshot.direction_table.to_dicts() if not snapshot.direction_table.is_empty() else []
    strengthening = [
        _format_direction_row(r)
        for r in sorted(dir_dicts, key=lambda x: -(x.get("delta_lift") or 0.0))[:top_n_rotation]
    ]
    weakening = [
        _format_direction_row(r)
        for r in sorted(dir_dicts, key=lambda x: (x.get("delta_lift") or 0.0))[:top_n_rotation]
    ]

    pulse_chart_html = build_pulse_chart_html(sorted_breadth)
    mli_chart_html = build_mli_chart_html(sorted_breadth, bands)
    rotation_scatter_html = build_rotation_scatter_html(snapshot)

    corr_r = snapshot.correlation_r
    corr_r_fmt = f"{corr_r:+.2f}" if corr_r is not None else "N/A"
    low_corr_warning = corr_r is not None and abs(corr_r) < 0.35

    archive_dates = (
        sorted(set(available_dates) | {snapshot.date.isoformat()}, reverse=True)
        if available_dates is not None
        else list_archived_report_dates(cfg.reports_dir, include_date=snapshot.date)
    )
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=jinja2.select_autoescape(["html", "xml", "j2"]),
    )
    template = env.get_template("dashboard.html.j2")
    html = template.render(
        plotly_js_version=plotly.offline.get_plotlyjs_version(),
        report_date=snapshot.date.isoformat(),
        available_dates=archive_dates,
        generated_at=generated_at,
        is_prelim=is_prelim,
        run_mode=run_mode,
        latest=latest_view,
        mli_regime=_describe_mli_regime(latest_dict.get("mli_pct"), bands),
        breadth_rows=breadth_views,
        pulse_chart_html=pulse_chart_html,
        mli_chart_html=mli_chart_html,
        rotation_scatter_html=rotation_scatter_html,
        bands=bands,
        snapshot=snapshot,
        level_tiers=level_tiers,
        top_strengthening=strengthening,
        top_weakening=weakening,
        eligible_industries_count=len(level_dicts),
        min_industry_base=cfg.min_industry_base,
        unclassified_med_fmt=_fmt_pct_ratio(snapshot.unclassified_med_63d),
        corr_r_fmt=corr_r_fmt,
        low_corr_warning=low_corr_warning,
        swing_radar=_format_swing_radar_view(swing_radar),
    )

    latest_p20 = latest_dict.get("pct_above_20d")
    latest_p50 = latest_dict.get("pct_above_50d")
    latest_b_spread = latest_dict.get("breadth_spread")
    if latest_b_spread is None and latest_p20 is not None and latest_p50 is not None:
        latest_b_spread = float(latest_p20) - float(latest_p50)

    summary = {
        "date": snapshot.date.isoformat(),
        "generated_at": generated_at,
        "run_mode": run_mode,
        "is_prelim": is_prelim,
        "market": {
            "sp500_close": latest_dict.get("sp500_close"),
            "sp500_chg_pct": latest_dict.get("sp500_chg_pct"),
            "sp500_is_proxy": bool(latest_dict.get("sp500_is_proxy", False)),
            "up_4pct": int(latest_dict.get("up_4pct") or 0),
            "dn_4pct": int(latest_dict.get("dn_4pct") or 0),
            "ratio_10d": latest_dict.get("ratio_10d"),
            "pct_above_20d": latest_p20,
            "pct_above_50d": latest_p50,
            "breadth_spread": round(float(latest_b_spread), 2) if latest_b_spread is not None else None,
            "breadth_universe_n": int(latest_dict.get("breadth_universe_n") or 0),
            "spy_atr_ext": latest_dict.get("spy_atr_ext"),
            "qqq_atr_ext": latest_dict.get("qqq_atr_ext"),
            "mom_universe_n": int(latest_dict.get("mom_universe_n") or 0),
            "mlt_n": int(latest_dict.get("mlt_n") or 0),
            "mli_pct": latest_dict.get("mli_pct"),
            "mli_regime": _describe_mli_regime(latest_dict.get("mli_pct"), bands),
        },
        "mli_bands": bands.to_dict(),
        "industry_summary": {
            "eligible_count": len(level_dicts),
            "strong_count": len(strong_rows),
            "weak_count": len(weak_rows),
            "correlation_r": round(corr_r, 4) if corr_r is not None else None,
            "unclassified_count": snapshot.unclassified_count,
            "unclassified_pct": round(snapshot.unclassified_pct, 2),
            "excluded_new_listings_count": snapshot.excluded_new_listings_count,
            "top_strong": [
                {
                    "industry": r["industry"],
                    "lift": round(float(r["lift"]), 2),
                    "z_score": round(float(r["z_score"]), 2),
                    "med_63d": round(float(r["med_63d"]) * 100.0, 1) if r.get("med_63d") is not None else None,
                    "archetype": r.get("archetype"),
                }
                for r in level_dicts[:5]
                if r.get("tier") == "strong"
            ],
            "top_strengthening": [
                {
                    "industry": r["industry"],
                    "delta_lift": round(float(r["delta_lift"]), 2),
                    "pace": round(float(r["pace"]) * 100.0, 1) if r.get("pace") is not None else None,
                }
                for r in sorted(dir_dicts, key=lambda x: -(x.get("delta_lift") or 0.0))[:5]
            ],
            "top_weakening": [
                {
                    "industry": r["industry"],
                    "delta_lift": round(float(r["delta_lift"]), 2),
                    "pace": round(float(r["pace"]) * 100.0, 1) if r.get("pace") is not None else None,
                }
                for r in sorted(dir_dicts, key=lambda x: (x.get("delta_lift") or 0.0))[:5]
            ],
        },
        "swing_radar": swing_radar.to_dict() if swing_radar is not None else None,
    }
    return html, summary


def sync_archive_to_site(
    settings: Settings,
    *,
    latest_date: dt.date | None = None,
) -> list[str]:
    """Sync ALL archived reports from `data/outputs/reports/YYYY-MM-DD/` into `site/`.

    Ensures ephemeral CI runners (where `site/` starts empty every run) always publish
    every historical date alongside root `site/index.html` and `site/history.json`.
    """
    site_dir = settings.site_dir
    site_dir.mkdir(parents=True, exist_ok=True)
    available_dates = list_archived_report_dates(settings.reports_dir)

    for d_str in available_dates:
        src_dir = settings.reports_dir / d_str
        dst_dir = site_dir / d_str
        dst_dir.mkdir(parents=True, exist_ok=True)
        src_html = src_dir / "index.html"
        src_summary = src_dir / "summary.json"
        if src_html.exists():
            shutil.copy2(src_html, dst_dir / "index.html")
        if src_summary.exists():
            shutil.copy2(src_summary, dst_dir / "summary.json")

    effective_latest = (
        latest_date.isoformat()
        if latest_date is not None
        else (available_dates[0] if available_dates else None)
    )
    if effective_latest is not None:
        latest_dir = settings.reports_dir / effective_latest
        if (latest_dir / "index.html").exists():
            shutil.copy2(latest_dir / "index.html", site_dir / "index.html")
        if (latest_dir / "summary.json").exists():
            shutil.copy2(latest_dir / "summary.json", site_dir / "summary.json")

    (site_dir / "history.json").write_text(
        json.dumps({"latest": effective_latest, "dates": available_dates}, indent=2),
        encoding="utf-8",
    )
    return available_dates


def write_and_publish_report(
    html: str,
    summary: dict[str, Any],
    report_date: dt.date,
    settings: Settings,
    *,
    sync_site: bool = True,
    publish_as_latest: bool = True,
) -> Path:
    """Write dated report under `data/outputs/reports/YYYY-MM-DD/` and sync all archives to `site/`."""
    date_str = report_date.isoformat()
    report_dir = settings.reports_dir / date_str
    report_dir.mkdir(parents=True, exist_ok=True)

    html_path = report_dir / "index.html"
    summary_path = report_dir / "summary.json"
    html_path.write_text(html, encoding="utf-8")
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    if sync_site:
        available = sync_archive_to_site(
            settings,
            latest_date=report_date if publish_as_latest else None,
        )
        logger.info(
            "Published report %s and synced %d archived date(s) to %s.",
            date_str,
            len(available),
            settings.site_dir,
        )
    return html_path
