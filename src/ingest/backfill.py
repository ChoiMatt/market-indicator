"""Orchestrates Nasdaq/EDGAR metadata sync, bootstrap, daily updates, and weekly split refresh."""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl

from config.settings import Settings
from src.ingest.alpaca_client import BENCHMARK_ETFS, AlpacaBarsClient
from src.ingest.calendar_utils import latest_trading_day, shift_trading_days
from src.ingest.edgar_client import SecEdgarClient
from src.ingest.nasdaq_dir import NasdaqDirectoryClient, is_common_or_adr
from src.ingest.sic_mapper import SicIndustryMapper, normalize_ticker_canonical
from src.ingest.sp500_client import Sp500Client
from src.ingest.storage import atomic_write_parquet, upsert_bars_partitioned, upsert_sp500

logger = logging.getLogger(__name__)


def sync_metadata(settings: Settings) -> pl.DataFrame:
    """Sync active US common/ADR tickers from Nasdaq Trader and enrich via SEC EDGAR + overrides."""
    mapper = SicIndustryMapper.from_csv(settings.sic_map_path)
    with (
        NasdaqDirectoryClient(settings) as nasdaq,
        SecEdgarClient(settings) as edgar,
    ):
        universe = nasdaq.fetch_us_equity_universe()
        enriched = edgar.enrich_tickers_with_sic(
            universe,
            mapper,
            cache_path=settings.cik_sic_cache_path,
            overrides_path=settings.ticker_overrides_path,
            seed_path=settings.sec_sic_seed_path,
        )
    atomic_write_parquet(enriched, settings.tickers_path)
    logger.info("Saved %d enriched tickers to %s.", enriched.height, settings.tickers_path)
    return enriched


def reclassify_local_tickers(settings: Settings) -> pl.DataFrame:
    """Re-apply CEF/common-stock filter, SIC map, and overrides to local `tickers.parquet` offline."""
    if not settings.tickers_path.exists():
        raise FileNotFoundError(f"Missing {settings.tickers_path}; run `--mode sync-meta` first.")

    mapper = SicIndustryMapper.from_csv(settings.sic_map_path)
    overrides = SecEdgarClient.load_ticker_overrides(settings.ticker_overrides_path)
    existing = pl.read_parquet(settings.tickers_path)

    kept_rows: list[dict[str, object]] = []
    dropped_count = 0
    for row in existing.to_dicts():
        sym = normalize_ticker_canonical(str(row["symbol"]))
        name = str(row.get("name") or "")
        if not is_common_or_adr(sym, name, is_etf=False, is_test=False):
            dropped_count += 1
            continue
        if sym in overrides:
            industry, sector = overrides[sym]
        else:
            industry, sector = mapper.lookup(row.get("sic_code"))
        row["symbol"] = sym
        row["industry"] = industry
        row["sector"] = sector
        kept_rows.append(row)

    updated = pl.DataFrame(kept_rows, schema=existing.schema).sort("symbol")
    atomic_write_parquet(updated, settings.tickers_path)
    unc = updated.filter(pl.col("industry") == "Unclassified").height
    logger.info(
        "Re-classified local tickers offline: kept=%d, dropped_non_common=%d, unclassified=%d (%.2f%%).",
        updated.height,
        dropped_count,
        unc,
        (unc / updated.height * 100.0) if updated.height else 0.0,
    )
    return updated


def _load_active_symbols(settings: Settings) -> list[str]:
    if not settings.tickers_path.exists():
        raise FileNotFoundError(
            f"Ticker universe missing at {settings.tickers_path}. Run `--mode bootstrap` or `--mode sync-meta` first."
        )
    tickers = pl.read_parquet(settings.tickers_path)
    if "active" in tickers.columns:
        tickers = tickers.filter(pl.col("active"))
    return tickers["symbol"].to_list()


def run_backfill(
    settings: Settings,
    *,
    trading_days: int | None = None,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    include_raw_filters: bool = False,
) -> int:
    """Bootstrap rolling OHLCV bars and keyless S&P 500 closes.

    Defaults to `settings.bootstrap_trading_days` (200 trading days) so the 6-month
    Section 3 Momentum Leader % chart renders completely on Day 1 without introducing
    10-year survivorship bias, while pulling 260 trading days for SPY/QQQ (1 API call)
    so EMA_50 and Wilder ATR_14 converge tightly.
    """
    effective_days = trading_days or settings.bootstrap_trading_days
    effective_end = end_date or latest_trading_day()
    effective_start = start_date or shift_trading_days(effective_end, -effective_days)
    benchmark_start = min(effective_start, shift_trading_days(effective_end, -260))

    if not settings.tickers_path.exists():
        sync_metadata(settings)

    symbols = _load_active_symbols(settings)
    logger.info(
        "Starting bootstrap for %d symbols from %s to %s (benchmarks from %s).",
        len(symbols),
        effective_start,
        effective_end,
        benchmark_start,
    )

    with AlpacaBarsClient(settings) as alpaca, Sp500Client(settings) as sp500:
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

        sp500_df = sp500.fetch_sp500(benchmark_start, effective_end)
        upsert_sp500(sp500_df, settings.sp500_path)

    logger.info("Bootstrap complete: %d partition rows written.", written)
    return written


def fetch_daily_update(
    settings: Settings,
    *,
    target_date: dt.date | None = None,
    lookback_days: int = 5,
    use_fred_csv: bool = True,
) -> dt.date:
    """Fetch trailing daily OHLCV bars (Alpaca) and keyless S&P 500 closes (^GSPC / FRED CSV)."""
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

    with Sp500Client(settings) as sp500:
        sp500_start = shift_trading_days(as_of, -30)
        sp500_df = sp500.fetch_sp500(
            sp500_start,
            as_of,
            use_yfinance=True,
            use_fred_csv=use_fred_csv,
        )
        upsert_sp500(sp500_df, settings.sp500_path)
        logger.info("Upserted %d S&P 500 observations.", sp500_df.height)

    return as_of


def reconcile_splits(
    settings: Settings,
    *,
    as_of: dt.date | None = None,
    trading_days: int | None = None,
) -> int:
    """Weekly full rolling `adjustment=split` bar refresh (140 trading days > 84d Δlift window)."""
    end_date = as_of or latest_trading_day()
    days_back = trading_days or settings.weekly_refresh_trading_days
    rolling_start = shift_trading_days(end_date, -days_back)
    symbols = _load_active_symbols(settings)

    with AlpacaBarsClient(settings) as alpaca:
        rolling_bars = alpaca.fetch_daily_bars(
            symbols,
            rolling_start,
            end_date,
            include_benchmarks=True,
            include_raw_filters=False,
        )
        written = upsert_bars_partitioned(rolling_bars, settings.bars_dir)

    logger.info(
        "Weekly split refresh complete (%s..%s, %d trading days): %d partition rows refreshed.",
        rolling_start,
        end_date,
        days_back,
        written,
    )
    return written


def run_weekly_refresh(settings: Settings, *, as_of: dt.date | None = None) -> int:
    """Sunday maintenance job: refresh Nasdaq Trader + incremental EDGAR SIC + 140d split bars."""
    sync_metadata(settings)
    return reconcile_splits(settings, as_of=as_of)
