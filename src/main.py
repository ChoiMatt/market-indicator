"""CLI entrypoint for the US Stock Market Breadth & Industry Momentum Monitor (1-API-Key Stack)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from pathlib import Path

import polars as pl

from config.settings import Settings, get_settings
from src.analytics.breadth import (
    compute_daily_breadth,
    compute_mli_percentile_bands,
    validate_health_guards,
)
from src.analytics.features import compute_stock_features
from src.analytics.industry import compute_industry_snapshots
from src.analytics.swing_radar import compute_sector_swing_radar
from src.ingest.backfill import (
    fetch_daily_update,
    reclassify_local_tickers,
    reconcile_splits,
    run_backfill,
    run_weekly_refresh,
    sync_metadata,
)
from src.ingest.calendar_utils import (
    ET_TZ,
    UTC_TZ,
    latest_trading_day,
    now_et,
)
from src.ingest.demo_data import generate_demo_dataset
from src.ingest.storage import query_bars_duckdb, upsert_daily_output
from src.render.html_report import (
    list_archived_report_dates,
    render_dashboard_html,
    sync_archive_to_site,
    write_and_publish_report,
)
from src.render.notify import send_notifications

logger = logging.getLogger(__name__)


def _configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _read_archived_summary(settings: Settings, session_date: dt.date) -> dict[str, object] | None:
    summary_path = settings.reports_dir / session_date.isoformat() / "summary.json"
    if not summary_path.exists():
        return None
    try:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _should_skip_scheduled_run(
    mode: str,
    *,
    settings: Settings | None = None,
    current_et: dt.datetime | None = None,
) -> tuple[bool, str]:
    """State-based idempotent schedule guard immune to multi-hour GitHub Actions cron delays.

    Determines the latest SIP-settled NYSE trading session (`session_close + 16m`) and
    checks whether that session is already published in `data/outputs/reports/`:
    - Off-DST early `prelim` (15:25 EST) resolves to yesterday (already published -> skips).
    - Off-DST early `eod` (20:37 EST) waits until 21:15 ET on `target_day` for FRED `SP500`.
    - Duplicate DST triggers skip cleanly once `target_day` is already published at that stage.
    - Multi-hour delayed crons (even 8+ hours late the next morning!) still execute and deploy
      because `target_day` is settled and not yet published at the requested stage.
    """
    cfg = settings or get_settings()
    now = current_et.astimezone(ET_TZ) if current_et is not None else now_et()
    if mode not in ("prelim", "eod"):
        return False, "ok"

    now_utc = now.astimezone(UTC_TZ)
    target_day = latest_trading_day(now_utc=now_utc, require_sip_settled=True)
    existing = _read_archived_summary(cfg, target_day)

    if mode == "prelim":
        if existing is not None:
            stage = "prelim" if existing.get("is_prelim") else "final EOD"
            return True, f"Session {target_day} already published ({stage})."
        return False, f"Session {target_day} is SIP-settled and not yet published."

    # mode == "eod": wait until 21:15 ET on the session date so FRED SP500 & settlements clear;
    # if delayed past midnight onto the next calendar day (`now.date() > target_day`), run immediately.
    if now.date() == target_day and (now.hour < 21 or (now.hour == 21 and now.minute < 15)):
        return (
            True,
            f"Waiting until 21:15 ET for EOD settlement & FRED SP500 (now {now:%H:%M} ET on {target_day}).",
        )

    if existing is not None:
        is_prelim = bool(existing.get("is_prelim", False))
        market_info = existing.get("market") if isinstance(existing.get("market"), dict) else {}
        sp500_is_proxy = bool(market_info.get("sp500_is_proxy", False))
        if not is_prelim and not sp500_is_proxy:
            return True, f"Session {target_day} already published as final EOD with official S&P 500."

    return False, f"Session {target_day} ready for final EOD reconciliation."


def run_analytics_and_render(
    settings: Settings,
    *,
    target_date: dt.date | None = None,
    is_prelim: bool = False,
    run_mode: str = "eod",
    industry_streak_days: int = 25,
    render_history: int = 1,
    skip_health_guard: bool = False,
    notify: bool = False,
) -> Path:
    """Compute breadth + industry analytics from local Parquet/DuckDB and publish HTML dashboard(s)."""
    if not settings.tickers_path.exists():
        raise FileNotFoundError(
            f"Missing {settings.tickers_path}. Run `--mode bootstrap` or `--mode demo`."
        )

    tickers_df = pl.read_parquet(settings.tickers_path)
    sp500_df = pl.read_parquet(settings.sp500_path) if settings.sp500_path.exists() else None

    all_bars = query_bars_duckdb(settings.bars_dir, end_date=target_date)
    if all_bars.is_empty():
        raise RuntimeError(
            f"No bars found under {settings.bars_dir}. Run `--mode bootstrap` or `--mode demo`."
        )

    features_df = compute_stock_features(all_bars)
    daily_breadth_new = compute_daily_breadth(
        all_bars,
        tickers_df,
        sp500_df,
        settings=settings,
        features_df=features_df,
        is_prelim=is_prelim,
    )
    if daily_breadth_new.is_empty():
        raise RuntimeError("Daily breadth calculation returned zero rows.")

    as_of = target_date or daily_breadth_new["date"].max()
    assert isinstance(as_of, dt.date)

    # Append-only point-in-time archive (Parquet + compact CSV)
    daily_breadth_full = upsert_daily_output(
        daily_breadth_new,
        settings.daily_breadth_path,
        key_cols=["date"],
        sort_cols=["date"],
    )
    settings.daily_breadth_csv_path.parent.mkdir(parents=True, exist_ok=True)
    daily_breadth_full.write_csv(settings.daily_breadth_csv_path)

    if not skip_health_guard:
        validate_health_guards(
            daily_breadth_full,
            as_of,
            min_breadth_universe_size=settings.min_breadth_universe_size,
        )

    bands = compute_mli_percentile_bands(
        daily_breadth_full,
        min_empirical_days=settings.min_empirical_mli_days,
    )

    available_dates = (
        daily_breadth_new.filter(pl.col("date") <= as_of)["date"].sort().to_list()
    )
    existing_archive = set(list_archived_report_dates(settings.reports_dir))
    n_render = max(1, int(render_history))
    if n_render == 1 and existing_archive:
        # Self-heal any missed sessions (up to 5) between last archived date and `as_of`
        last_archived = dt.date.fromisoformat(max(existing_archive))
        missed = [d for d in available_dates if last_archived < d <= as_of]
        render_dates = missed[-5:] if missed else [as_of]
    else:
        render_dates = available_dates[-n_render:]
    ind_dates = available_dates[-(len(render_dates) + industry_streak_days) :]

    industry_hist, snapshots_by_date = compute_industry_snapshots(
        all_bars,
        tickers_df,
        ind_dates,
        settings=settings,
        features_df=features_df,
    )
    if as_of not in snapshots_by_date:
        raise RuntimeError(f"Could not compute industry snapshot for {as_of}.")

    if not industry_hist.is_empty():
        upsert_daily_output(
            industry_hist,
            settings.industry_daily_path,
            key_cols=["date", "industry"],
            sort_cols=["date", "industry"],
        )

    # Pre-compute complete archive date list so every newly rendered page's dropdown lists all dates
    all_archive_dates = sorted(
        existing_archive | {d.isoformat() for d in render_dates},
        reverse=True,
    )

    latest_report_path: Path | None = None
    latest_summary: dict[str, object] | None = None
    for d in render_dates:
        snap = snapshots_by_date.get(d)
        if snap is None:
            continue
        is_latest_day = d == as_of
        breadth_upto_d = daily_breadth_full.filter(pl.col("date") <= d)
        radar = compute_sector_swing_radar(
            features_df,
            tickers_df,
            breadth_upto_d,
            d,
            settings=settings,
        )
        html, summary = render_dashboard_html(
            breadth_upto_d,
            bands,
            snap,
            swing_radar=radar,
            settings=settings,
            is_prelim=is_prelim if is_latest_day else False,
            run_mode=run_mode,
            available_dates=all_archive_dates,
        )
        rpath = write_and_publish_report(
            html,
            summary,
            d,
            settings,
            sync_site=False,
            publish_as_latest=is_latest_day,
        )
        if is_latest_day:
            latest_report_path = rpath
            latest_summary = summary

    synced_dates = sync_archive_to_site(settings, latest_date=as_of)
    logger.info(
        "Synced %d archived dashboard(s) to %s (latest=%s).",
        len(synced_dates),
        settings.site_dir,
        as_of,
    )

    if notify and latest_summary is not None:
        send_notifications(latest_summary, settings)

    assert latest_report_path is not None
    return latest_report_path


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="market-monitor",
        description="US Stock Market Breadth & Industry Momentum Monitor ($0/mo, 1-API-Key Stack)",
    )
    parser.add_argument(
        "--mode",
        required=True,
        choices=[
            "prelim",
            "eod",
            "bootstrap",
            "weekly-refresh",
            "sync-meta",
            "backfill",
            "reconcile-splits",
            "render",
            "demo",
        ],
        help="Pipeline mode to execute.",
    )
    parser.add_argument(
        "--date",
        type=dt.date.fromisoformat,
        default=None,
        help="Optional target trading date (YYYY-MM-DD). Defaults to latest NYSE session.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Trading days for `--mode bootstrap` / `backfill` (default: 200).",
    )
    parser.add_argument(
        "--start-date",
        type=dt.date.fromisoformat,
        default=None,
        help="Optional explicit start date for `--mode bootstrap` / `backfill`.",
    )
    parser.add_argument(
        "--include-raw-filters",
        action="store_true",
        help="Fetch raw unadjusted close/volume alongside split-adjusted bars during bootstrap.",
    )
    parser.add_argument(
        "--check-schedule",
        action="store_true",
        help="Exit 0 silently if current ET time / NYSE calendar does not match scheduled window.",
    )
    parser.add_argument(
        "--skip-health-guard",
        action="store_true",
        help="Bypass minimum breadth universe assertion (useful for small custom tests).",
    )
    parser.add_argument(
        "--reclassify",
        action="store_true",
        help="Re-apply CEF filters, SIC map, and ticker overrides to local tickers.parquet before rendering.",
    )
    parser.add_argument(
        "--render-history",
        type=int,
        default=1,
        help="Number of recent trading days to render as archived daily dashboards (default: 1; e.g. 20 for ~1 month).",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Send Telegram / Discord daily digest if credentials are configured.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    _configure_logging(verbose=args.verbose)
    settings = get_settings()

    if args.check_schedule:
        should_skip, reason = _should_skip_scheduled_run(args.mode, settings=settings)
        if should_skip:
            logger.info("Schedule guard skipped `%s`: %s", args.mode, reason)
            return 0

    if args.mode == "sync-meta":
        sync_metadata(settings)
        return 0

    if args.mode in ("bootstrap", "backfill"):
        sync_metadata(settings)
        run_backfill(
            settings,
            trading_days=args.days,
            start_date=args.start_date,
            end_date=args.date,
            include_raw_filters=args.include_raw_filters,
        )
        run_analytics_and_render(
            settings,
            target_date=args.date,
            is_prelim=False,
            run_mode="bootstrap",
            render_history=max(1, args.render_history),
            skip_health_guard=args.skip_health_guard,
            notify=args.notify,
        )
        return 0

    if args.mode == "weekly-refresh":
        run_weekly_refresh(settings, as_of=args.date)
        return 0

    if args.mode == "reconcile-splits":
        reconcile_splits(settings, as_of=args.date)
        return 0

    if args.mode == "prelim":
        as_of = fetch_daily_update(settings, target_date=args.date, use_fred_csv=True)
        run_analytics_and_render(
            settings,
            target_date=as_of,
            is_prelim=True,
            run_mode="prelim",
            skip_health_guard=args.skip_health_guard,
            notify=args.notify,
        )
        return 0

    if args.mode == "eod":
        as_of = fetch_daily_update(settings, target_date=args.date, use_fred_csv=True)
        run_analytics_and_render(
            settings,
            target_date=as_of,
            is_prelim=False,
            run_mode="eod",
            skip_health_guard=args.skip_health_guard,
            notify=args.notify,
        )
        return 0

    if args.mode == "render":
        if args.reclassify:
            reclassify_local_tickers(settings)
        run_analytics_and_render(
            settings,
            target_date=args.date,
            is_prelim=False,
            run_mode="render",
            render_history=max(1, args.render_history),
            skip_health_guard=args.skip_health_guard,
            notify=args.notify,
        )
        return 0

    if args.mode == "demo":
        as_of = generate_demo_dataset(settings, end_date=args.date)
        report_path = run_analytics_and_render(
            settings,
            target_date=as_of,
            is_prelim=False,
            run_mode="demo",
            skip_health_guard=args.skip_health_guard,
            notify=False,
        )
        logger.info("Demo dashboard ready: %s", report_path)
        return 0

    parser.error(f"Unsupported mode: {args.mode}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
