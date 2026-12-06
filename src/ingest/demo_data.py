"""Deterministic realistic synthetic market dataset for zero-key `--mode demo` preview."""

from __future__ import annotations

import datetime as dt
import logging

import numpy as np
import polars as pl

from config.settings import Settings
from src.ingest.calendar_utils import latest_trading_day, shift_trading_days, trading_days_between
from src.ingest.storage import atomic_write_parquet, upsert_bars_partitioned, upsert_sp500

logger = logging.getLogger(__name__)

# Industry blueprints: (industry, sector, sic, count, drift_early, drift_late, dispersion, tail_boost)
# Designed to showcase all 5 Section 5.3 playbook archetypes realistically.
DEMO_INDUSTRY_SPECS: list[tuple[str, str, str, int, float, float, float, float]] = [
    ("Semiconductors", "Technology", "3674", 68, 0.0028, 0.0042, 0.019, 0.0),
    ("Electrical Equipment & Power", "Industrials", "3612", 56, 0.0022, 0.0038, 0.016, 0.0),
    ("Aerospace & Defense", "Industrials", "3721", 52, 0.0020, 0.0032, 0.015, 0.0),
    ("Gold & Precious Metals", "Materials", "1041", 44, 0.0025, 0.0030, 0.019, 0.0),
    ("Software & Cloud", "Technology", "7372", 145, 0.0012, 0.0024, 0.021, 0.0),
    ("Testing & Scientific Instruments", "Technology", "3825", 48, 0.0014, 0.0021, 0.016, 0.0),
    ("Oil & Gas Midstream", "Energy", "4610", 42, 0.0015, 0.0018, 0.013, 0.0),
    ("Biotech & Pharma", "Health Care", "2836", 150, -0.0026, -0.0018, 0.026, 0.34),  # Narrow-Breadth Trap
    ("Health Care Services", "Health Care", "8062", 60, -0.0002, -0.0008, 0.014, 0.16),  # Defensive Illusion
    ("Crypto & Specialty Finance", "Financials", "6199", 58, 0.0046, -0.0062, 0.024, 0.0),  # Fading Leader
    ("Construction & Engineering", "Industrials", "1520", 46, -0.0042, 0.0036, 0.016, 0.0),  # Early Turnaround
    ("Regional & Commercial Banks", "Financials", "6021", 135, 0.0009, 0.0012, 0.015, 0.0),
    ("Capital Markets & Asset Mgmt", "Financials", "6211", 72, 0.0014, 0.0016, 0.016, 0.0),
    ("Insurance", "Financials", "6311", 68, 0.0010, 0.0006, 0.012, 0.0),
    ("REITs & Real Estate", "Real Estate", "6798", 110, -0.0008, -0.0005, 0.014, 0.0),
    ("Medical Devices & Instruments", "Health Care", "3841", 78, 0.0005, 0.0011, 0.017, 0.0),
    ("Oil & Gas Exploration & Prod", "Energy", "1311", 64, 0.0004, -0.0014, 0.020, 0.0),
    ("Oil & Gas Services & Equipment", "Energy", "1389", 40, -0.0004, -0.0022, 0.021, 0.0),
    ("Utilities - Electric & Gas", "Utilities", "4911", 58, 0.0006, 0.0004, 0.011, 0.0),
    ("Industrial Machinery & Robotics", "Industrials", "3569", 74, 0.0011, 0.0015, 0.016, 0.0),
    ("Building Products & Materials", "Industrials", "3272", 44, -0.0012, 0.0010, 0.017, 0.0),
    ("Chemicals & Specialty Materials", "Materials", "2821", 56, -0.0009, -0.0016, 0.016, 0.0),
    ("Steel & Aluminum", "Materials", "3312", 34, -0.0018, 0.0014, 0.019, 0.0),
    ("Automobiles & EVs", "Consumer Discretionary", "3711", 42, -0.0015, -0.0024, 0.024, 0.0),
    ("Airlines & Air Freight", "Industrials", "4512", 34, 0.0006, -0.0018, 0.020, 0.0),
    ("Railroads & Trucking", "Industrials", "4213", 36, 0.0002, 0.0007, 0.015, 0.0),
    ("E-Commerce & Internet Media", "Communication Services", "7375", 66, 0.0018, 0.0020, 0.020, 0.0),
    ("Media & Entertainment", "Communication Services", "7812", 48, -0.0006, -0.0012, 0.018, 0.0),
    ("Gaming, Leisure & Travel", "Consumer Discretionary", "7990", 52, 0.0003, -0.0010, 0.019, 0.0),
    ("Specialty & Broadline Retail", "Consumer Discretionary", "5311", 68, -0.0005, -0.0015, 0.019, 0.0),
    ("Restaurants & Food Service", "Consumer Discretionary", "5812", 42, -0.0002, 0.0004, 0.016, 0.0),
    ("Apparel, Footwear & Luxury", "Consumer Discretionary", "2300", 38, -0.0014, -0.0028, 0.019, 0.0),
    ("Packaged Food & Agribusiness", "Consumer Staples", "2000", 48, -0.0007, -0.0006, 0.012, 0.0),
    ("Commercial & Business Services", "Industrials", "7389", 72, 0.0005, 0.0008, 0.015, 0.0),
    ("Computer & Hardware", "Technology", "3571", 44, 0.0016, 0.0018, 0.019, 0.0),
    ("Telecom & Networking Equipment", "Technology", "3661", 36, 0.0019, 0.0026, 0.018, 0.0),
    ("Unclassified", "Unclassified", "", 28, 0.0001, 0.0001, 0.017, 0.0),
]


def generate_demo_dataset(
    settings: Settings,
    *,
    num_trading_days: int = 260,
    end_date: dt.date | None = None,
    seed: int = 20261207,
) -> dt.date:
    """Populate `data/` with a realistic multi-regime synthetic market dataset."""
    rng = np.random.default_rng(seed)
    as_of = end_date or latest_trading_day()
    start = shift_trading_days(as_of, -(num_trading_days + 15))
    all_days = trading_days_between(start, as_of)[-num_trading_days:]
    n_days = len(all_days)

    # Market factor with realistic rally, pullback, washout, and recovery thrust
    mkt = rng.normal(0.0005, 0.0085, size=n_days)
    # Inject a realistic washout ~12 trading days ago and a breadth thrust ~4 days ago
    if n_days >= 30:
        mkt[-14:-10] = np.array([-0.018, -0.024, -0.016, -0.028])
        mkt[-6:-2] = np.array([0.022, 0.019, 0.012, 0.015])
        mkt[-2:] = np.array([0.006, 0.009])

    # Build SPY, QQQ, SP500 series
    spy_ret = mkt + rng.normal(0.0, 0.0015, size=n_days)
    qqq_ret = 1.25 * mkt + rng.normal(0.0002, 0.0030, size=n_days)
    sp500_ret = mkt + rng.normal(0.0, 0.0008, size=n_days)

    spy_close = 520.0 * np.cumprod(1.0 + spy_ret)
    qqq_close = 450.0 * np.cumprod(1.0 + qqq_ret)
    sp500_close = 5350.0 * np.cumprod(1.0 + sp500_ret)

    sp500_df = pl.DataFrame(
        {
            "date": all_days,
            "close": sp500_close.round(2),
            "source": ["demo_fred"] * n_days,
        }
    )
    upsert_sp500(sp500_df, settings.sp500_path)

    bar_frames: list[pl.DataFrame] = []
    for sym, closes, base_vol in (
        ("SPY", spy_close, 68_000_000.0),
        ("QQQ", qqq_close, 44_000_000.0),
    ):
        spread = rng.uniform(0.004, 0.014, size=n_days)
        highs = closes * (1.0 + spread)
        lows = closes * (1.0 - spread)
        opens = closes / (1.0 + rng.normal(0.0, 0.004, size=n_days))
        vols = base_vol * rng.uniform(0.75, 1.45, size=n_days)
        bar_frames.append(
            pl.DataFrame(
                {
                    "symbol": [sym] * n_days,
                    "date": all_days,
                    "open": opens.round(2),
                    "high": np.maximum(highs, np.maximum(opens, closes)).round(2),
                    "low": np.minimum(lows, np.minimum(opens, closes)).round(2),
                    "close": closes.round(2),
                    "volume": vols.round(0),
                    "vwap": closes.round(2),
                    "trade_count": (vols / 150.0).astype(np.int64),
                    "raw_close": closes.round(2),
                    "raw_volume": vols.round(0),
                }
            )
        )

    ticker_rows: list[dict[str, object]] = []
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    sym_counter = 1
    pivot_idx = max(0, n_days - 28)

    for ind_name, sector, sic_code, count, drift_early, drift_late, disp, tail_boost in DEMO_INDUSTRY_SPECS:
        # Industry common factor
        ind_drift = np.where(np.arange(n_days) < pivot_idx, drift_early, drift_late)
        ind_shock = rng.normal(0.0, 0.006, size=n_days) + ind_drift
        beta = float(rng.uniform(0.85, 1.30))

        for j in range(count):
            sym = f"D{sym_counter:04d}"
            sym_counter += 1
            ticker_rows.append(
                {
                    "symbol": sym,
                    "name": f"{ind_name} Corp #{j + 1}",
                    "type": "ADRC" if j % 11 == 0 else "CS",
                    "primary_exchange": "XNAS" if j % 2 == 0 else "XNYS",
                    "cik": f"{1000000 + sym_counter:010d}" if sic_code else None,
                    "sic_code": sic_code or None,
                    "sic_description": ind_name if sic_code else None,
                    "industry": ind_name,
                    "sector": sector,
                    "active": True,
                    "updated_at": now_iso,
                }
            )

            # Simulate a handful of recent IPOs:
            # - 45d IPOs (excluded from %>50D & U_mom)
            # - 72d IPOs (included in U_mom >=63d, excluded from fixed-cohort Δlift <84d)
            if j == count - 1 and count >= 50:
                active_days = all_days[-45:]
            elif j == count - 2 and count >= 55:
                active_days = all_days[-72:]
            else:
                active_days = all_days
            m = len(active_days)

            stock_noise = rng.normal(0.0, disp, size=m)
            daily_ret = beta * mkt[-m:] + ind_shock[-m:] + stock_noise

            # Inject narrow-breadth outlier winners in Biotech & Pharma (tail_boost)
            if tail_boost > 0.0 and (j / count) < tail_boost:
                daily_ret[-63:] += 0.0085

            daily_ret = np.clip(daily_ret, -0.35, 0.45)
            init_price = float(rng.uniform(14.0, 140.0))
            closes = init_price * np.cumprod(1.0 + daily_ret)
            closes = np.maximum(closes, 5.25)

            spread = rng.uniform(0.006, 0.022, size=m)
            opens = closes / (1.0 + rng.normal(0.0, 0.006, size=m))
            highs = np.maximum(closes * (1.0 + spread), np.maximum(opens, closes))
            lows = np.minimum(closes * (1.0 - spread), np.minimum(opens, closes))
            base_vol = float(rng.uniform(420_000.0, 4_500_000.0))
            vols = base_vol * rng.uniform(0.7, 1.5, size=m)

            bar_frames.append(
                pl.DataFrame(
                    {
                        "symbol": [sym] * m,
                        "date": active_days,
                        "open": opens.round(2),
                        "high": highs.round(2),
                        "low": lows.round(2),
                        "close": closes.round(2),
                        "volume": vols.round(0),
                        "vwap": closes.round(2),
                        "trade_count": (vols / 120.0).astype(np.int64),
                        "raw_close": closes.round(2),
                        "raw_volume": vols.round(0),
                    }
                )
            )

    tickers_df = pl.DataFrame(ticker_rows).sort("symbol")
    atomic_write_parquet(tickers_df, settings.tickers_path)

    all_bars = pl.concat(bar_frames, how="vertical")
    # Clean any existing demo partitions before writing fresh deterministic bars
    if settings.bars_dir.exists():
        for pf in settings.bars_dir.glob("year=*/bars.parquet"):
            pf.unlink()
    upsert_bars_partitioned(all_bars, settings.bars_dir)
    logger.info(
        "Generated demo dataset: %d tickers, %d bars ending %s.",
        tickers_df.height,
        all_bars.height,
        as_of,
    )
    return as_of
