"""Orchestrates metadata sync, 120d fast bootstrap, multi-year backfill, and split reconciliation."""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl

from config.settings import Settings
from src.ingest.alpaca_client import BENCHMARK_ETFS, AlpacaBarsClient
from src.ingest.calendar_utils import latest_trading_day, shift_trading_days
from src.ingest.edgar_client import SecEdgarClient
from src.ingest.fred_client import FredSp500Client
from src.ingest.massive_ref import MassiveReferenceClient
from src.ingest.sic_mapper import SicIndustryMapper
from src.ingest.storage import atomic_write_parquet, upsert_bars_partitioned, upsert_sp500

logger = logging.getLogger(__name__)


def sync_metadata(
    settings: Settings,
    *,
    include_delisted: bool = False,
    max_massive_fallback: int = 25,
) -> pl.DataFrame:
    """Sync active US CS/ADRC tickers from Massive.com and map SIC codes via SEC EDGAR."""
    mapper = SicIndustryMapper.from_csv(settings.sic_map_path)
    with (
        MassiveReferenceClient(settings) as massive,
        SecEdgarClient(settings) as edgar,
    ):
        universe = massive.fetch_us_equity_universe(include_delisted=include_delisted)
        enriched = edgar.enrich_tickers_with_sic(
            universe,
            mapper,
            cache_path=settings.cik_sic_cache_path,
            massive_fallback=massive,
            max_massive_fallback=max_massive_fallback,
        )
    atomic_write_parquet(enriched, settings.tickers_path)
    logger.info("Saved %d tickers to %s.", enriched.height, settings.tickers_path)
    return enriched


def _load_active_symbols(settings: Settings) -> list[str]:
    if not settings.tickers_path.exists():
        raise FileNotFoundError(
            f"Ticker universe missing at {settings.tickers_path}. Run `--mode sync-meta` first."
        )
    tickers = pl.read_parquet(settings.tickers_path)
    if "active" in tickers.columns:
        tickers = tickers.filter(pl.col("active"))
    return tickers["symbol"].to_list()


def run_backfill(
    settings: Settings,
    *,
    trading_days: int = 120,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    include_raw_filters: bool = False,
) -> int:
    """Backfill OHLCV bars and S&P 500 history.

    Even on a fast 120-trading-day stock backfill, pulls 260 trading days for
    SPY & QQQ (just 1 API call) so EMA_50 and Wilder ATR_14 converge accurately.
    """
    effective_end = end_date or latest_trading_day()
    effective_start = start_date or shift_trading_days(effective_end, -trading_days)
    benchmark_start = min(effective_start, shift_trading_days(effective_end, -260))

    symbols = _load_active_symbols(settings)
    logger.info(
        "Starting backfill for %d symbols from %s to %s (benchmarks from %s).",
        len(symbols),
        effective_start,
        effective_end,
        benchmark_start,
    )

    with AlpacaBarsClient(settings) as alpaca, FredSp500Client(settings) as fred:
        bench_df = alpaca.fetch_daily_bars(
            list(BENCHMARK_ETFS),
            benchmark_start,
            effective_end,
            include_benchmarks=True,
            include_raw_filters=False,
        )
        upsert_bars_partitioned(bench_df, settings.bars_dir)

        bars_df = alpaca.fetch_daily_bars(
            symbols,
            effective_start,
            effective_end,
            include_benchmarks=False,
            include_raw_filters=include_raw_filters,
        )
        written = upsert_bars_partitioned(bars_df, settings.bars_dir)

        sp500_df = fred.fetch_sp500(benchmark_start, effective_end)
        upsert_sp500(sp500_df, settings.sp500_path)

    logger.info("Backfill complete: %d partition rows written.", written)
    return written


def fetch_daily_update(
    settings: Settings,
    *,
    target_date: dt.date | None = None,
    lookback_days: int = 5,
    fetch_fred: bool = True,
) -> dt.date:
    """Fetch recent daily OHLCV bars (plus optional FRED SP500) for prelim or EOD runs."""
    as_of = target_date or latest_trading_day()
    start = shift_trading_days(as_of, -lookback_days)
    symbols = _load_active_symbols(settings)

    with AlpacaBarsClient(settings) as alpaca:
        bars_df = alpaca.fetch_daily_bars(
            symbols,
            start,
            as_of,
            include_benchmarks=True,
            include_raw_filters=False,
        )
        upsert_bars_partitioned(bars_df, settings.bars_dir)
        logger.info("Upserted %d daily bars covering %s..%s.", bars_df.height, start, as_of)

    if fetch_fred:
        with FredSp500Client(settings) as fred:
            sp500_start = shift_trading_days(as_of, -30)
            sp500_df = fred.fetch_sp500(sp500_start, as_of)
            upsert_sp500(sp500_df, settings.sp500_path)
            logger.info("Upserted %d FRED SP500 observations.", sp500_df.height)

    return as_of


def reconcile_splits(
    settings: Settings,
    *,
    as_of: dt.date | None = None,
    calendar_window_days: int | None = None,
) -> int:
    """Keep split-adjusted historical prices consistent across incremental updates.

    1. Queries Alpaca corporate actions for stocks that split over the last 30 days
       and re-pulls their full local history (if any splits are detected).
    2. Also refreshes a rolling 150-calendar-day window (> 84 trading days required
       for fixed-cohort `Δlift`) across all active symbols to eliminate split cliffs.
    """
    end_date = as_of or latest_trading_day()
    window = calendar_window_days or settings.reconcile_split_calendar_days
    rolling_start = end_date - dt.timedelta(days=window)
    symbols = _load_active_symbols(settings)

    with AlpacaBarsClient(settings) as alpaca:
        split_syms = alpaca.fetch_recent_split_symbols(
            end_date - dt.timedelta(days=30),
            end_date,
        )
        if split_syms:
            logger.info("Detected %d recent split symbols; re-fetching full history.", len(split_syms))
            full_start = dt.date(2016, 1, 1)
            split_bars = alpaca.fetch_daily_bars(
                split_syms,
                full_start,
                end_date,
                include_benchmarks=False,
                include_raw_filters=True,
            )
            upsert_bars_partitioned(split_bars, settings.bars_dir, replace_symbols=split_syms)

        rolling_bars = alpaca.fetch_daily_bars(
            symbols,
            rolling_start,
            end_date,
            include_benchmarks=True,
            include_raw_filters=False,
        )
        written = upsert_bars_partitioned(rolling_bars, settings.bars_dir)

    logger.info(
        "Split reconciliation complete (%s..%s): %d partition rows refreshed.",
        rolling_start,
        end_date,
        written,
    )
    return written
