"""Unit tests for Sections 1-3: Daily Breadth, 4% Pulse, ATR Extension, and MLI %."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl
import pytest

from config.settings import Settings
from src.analytics.breadth import (
    REFERENCE_10Y_MLI_BANDS,
    HealthGuardError,
    compute_daily_breadth,
    compute_mli_percentile_bands,
    validate_health_guards,
)
from src.analytics.features import (
    compute_benchmark_atr_extension,
    compute_ema,
    compute_stock_features,
    compute_wilder_atr,
)


def _trading_dates(n: int, start: dt.date = dt.date(2026, 1, 2)) -> list[dt.date]:
    days: list[dt.date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += dt.timedelta(days=1)
    return days


def test_ema_and_wilder_atr_exact_formulas() -> None:
    # Verify EMA_50 uses alpha = 2/51 seeded with SMA(50)
    vals = np.arange(1.0, 61.0, dtype=np.float64)
    ema50 = compute_ema(vals, period=50)
    assert math.isnan(ema50[48])
    assert math.isclose(ema50[49], float(np.mean(vals[:50])), rel_tol=1e-12)
    alpha = 2.0 / 51.0
    expected_50 = alpha * vals[50] + (1.0 - alpha) * ema50[49]
    assert math.isclose(ema50[50], expected_50, rel_tol=1e-12)

    # Verify Wilder ATR_14 uses alpha = 1/14 (RMA), NOT 2/15 EMA
    n = 25
    close = np.full(n, 100.0, dtype=np.float64)
    high = np.full(n, 102.0, dtype=np.float64)
    low = np.full(n, 98.0, dtype=np.float64)
    # Day 14 has a sharp gap-up true range of 10.0 (H=110, L=104, prev_C=100 -> TR=10)
    high[14] = 110.0
    low[14] = 104.0
    close[14] = 108.0

    atr = compute_wilder_atr(high, low, close, period=14)
    assert math.isnan(atr[12])
    assert math.isclose(atr[13], 4.0, rel_tol=1e-12)
    # Wilder recurrence: (4.0 * 13 + 10.0) / 14 = 62 / 14
    assert math.isclose(atr[14], 62.0 / 14.0, rel_tol=1e-12)


def test_benchmark_atr_extension_formula() -> None:
    days = _trading_dates(65)
    # Linear uptrend where H = C + 2, L = C - 2 -> constant TR = 4.0
    closes = [100.0 + 0.5 * i for i in range(len(days))]
    bars = pl.DataFrame(
        {
            "symbol": ["SPY"] * len(days),
            "date": days,
            "open": closes,
            "high": [c + 2.0 for c in closes],
            "low": [c - 2.0 for c in closes],
            "close": closes,
            "volume": [50_000_000.0] * len(days),
            "raw_close": closes,
            "raw_volume": [50_000_000.0] * len(days),
        }
    )
    res = compute_benchmark_atr_extension(bars, "SPY")
    last = res.tail(1).to_dicts()[0]
    assert last["spy_ema50"] is not None
    assert last["spy_atr14"] is not None
    expected_ext = (last["spy_close"] - last["spy_ema50"]) / last["spy_atr14"]
    assert math.isclose(last["spy_atr_ext"], expected_ext, rel_tol=1e-12)
    assert last["spy_atr_ext"] > 0.0


def test_breadth_universes_4pct_counts_10d_ratio_and_sma_exclusions() -> None:
    days = _trading_dates(70)
    rows: list[dict[str, object]] = []

    def _add_stock(sym: str, prices: list[float], vol: float, start_idx: int = 0) -> None:
        for idx, p in enumerate(prices):
            d = days[start_idx + idx]
            rows.append(
                {
                    "symbol": sym,
                    "date": d,
                    "open": p,
                    "high": p * 1.01,
                    "low": p * 0.99,
                    "close": p,
                    "volume": vol,
                    "raw_close": p,
                    "raw_volume": vol,
                }
            )

    # Stock A: steady 10.0 then +5% on final day (in BOTH U_breadth and U_mom since 10.5*600k = $6.3M)
    p_a = [10.0] * 69 + [10.5]
    _add_stock("AAA", p_a, vol=600_000.0)

    # Stock B: steady 10.0 then -4.5% on final day (in U_breadth: vol=350k, NOT in U_mom: $Vol=$3.34M < $5M)
    p_b = [10.0] * 69 + [9.55]
    _add_stock("BBB", p_b, vol=350_000.0)

    # Stock C: $100 stock with vol=100k -> NOT in U_breadth (vol<300k), YES in U_mom ($Vol=$10M >= $5M), +30% over 63d
    p_c = [100.0] * 60 + [130.0] * 10
    _add_stock("CCC", p_c, vol=100_000.0)

    # Stock D: Penny stock $4.50 -> excluded from BOTH universes
    p_d = [4.5] * 69 + [4.95]
    _add_stock("DDD", p_d, vol=1_000_000.0)

    # Stock E: Recent IPO (only 10 trading days) -> counted in U_breadth N & UP 4%, excluded from %>20D & %>50D & U_mom
    p_e = [20.0] * 9 + [21.0]
    _add_stock("EEE", p_e, vol=500_000.0, start_idx=60)

    # Benchmark ETF SPY (must NOT be counted in breadth or momentum stock universes!)
    p_spy = [500.0 + i * 0.2 for i in range(70)]
    _add_stock("SPY", p_spy, vol=80_000_000.0)
    _add_stock("QQQ", [420.0 + i * 0.2 for i in range(70)], vol=50_000_000.0)

    bars_df = pl.DataFrame(rows)
    tickers_df = pl.DataFrame(
        {
            "symbol": ["AAA", "BBB", "CCC", "DDD", "EEE", "SPY", "QQQ"],
            "type": ["CS", "CS", "ADRC", "CS", "CS", "ETF", "ETF"],
            "industry": ["Semiconductors"] * 5 + ["ETF", "ETF"],
            "sector": ["Technology"] * 5 + ["ETF", "ETF"],
        }
    )

    # Give official SP500 up to second-to-last day so final day tests SPY-return proxy cleanly
    sp500_df = pl.DataFrame(
        {
            "date": days[:-1],
            "close": [5000.0 + i * 2.0 for i in range(69)],
            "source": ["fred_api"] * 69,
        }
    )

    breadth = compute_daily_breadth(bars_df, tickers_df, sp500_df, settings=Settings(), is_prelim=True)
    last = breadth.tail(1).to_dicts()[0]

    # U_breadth on final day = {AAA, BBB, EEE} -> 3 stocks
    assert last["breadth_universe_n"] == 3
    # UP 4%: AAA (+5%), EEE (+5%) -> 2; DN 4%: BBB (-4.5%) -> 1
    assert last["up_4pct"] == 2
    assert last["dn_4pct"] == 1
    # 10-day window sums: 2 UP / 1 DN (since prior 9 days had 0% returns for AAA/BBB/EEE) -> ratio = 2.0
    assert math.isclose(last["ratio_10d"], 2.0, rel_tol=1e-12)
    # %>20D & %>50D exclude EEE (<20 bars): AAA is above SMA, BBB is below SMA -> 50.0%
    assert math.isclose(last["pct_above_20d"], 50.0, rel_tol=1e-12)
    assert math.isclose(last["pct_above_50d"], 50.0, rel_tol=1e-12)
    assert math.isclose(last["breadth_spread"], 0.0, abs_tol=1e-12)
    # U_mom on final day = {AAA (ret_63d=+5%), CCC (ret_63d=+30%)} -> N=2, MLT=1 -> MLI=50%
    assert last["mom_universe_n"] == 2
    assert last["mlt_n"] == 1
    assert math.isclose(last["mli_pct"], 50.0, rel_tol=1e-12)
    # SP500 final day should use SPY proxy cleanly
    assert last["sp500_is_proxy"] is True
    assert last["sp500_close"] is not None


def test_mli_percentile_bands_fallback_and_empirical() -> None:
    short_df = pl.DataFrame(
        {
            "date": _trading_dates(60),
            "mli_pct": [10.0 + (i % 15) for i in range(60)],
        }
    )
    bands_short = compute_mli_percentile_bands(short_df, min_empirical_days=252)
    assert bands_short.source == "reference_10y"
    assert bands_short.p05 == REFERENCE_10Y_MLI_BANDS["p05"]
    assert bands_short.p95 == REFERENCE_10Y_MLI_BANDS["p95"]
    assert bands_short.sample_days == 60
    assert bands_short.empirical_p50 is not None

    long_vals = np.linspace(2.0, 42.0, 300)
    long_df = pl.DataFrame(
        {
            "date": _trading_dates(300),
            "mli_pct": long_vals.tolist(),
        }
    )
    bands_long = compute_mli_percentile_bands(long_df, min_empirical_days=252)
    assert bands_long.source == "empirical"
    assert bands_long.sample_days == 300
    assert math.isclose(bands_long.p50, float(np.percentile(long_vals, 50)), rel_tol=1e-9)


def test_health_guards_reject_undersized_or_missing_benchmarks() -> None:
    day = dt.date(2026, 11, 20)
    df_bad_n = pl.DataFrame(
        {
            "date": [day],
            "breadth_universe_n": [420],
            "spy_close": [580.0],
            "qqq_close": [500.0],
        }
    )
    with pytest.raises(HealthGuardError, match="too small"):
        validate_health_guards(df_bad_n, day, min_breadth_universe_size=1500)

    df_bad_spy = pl.DataFrame(
        {
            "date": [day],
            "breadth_universe_n": [2100],
            "spy_close": [None],
            "qqq_close": [500.0],
        },
        schema={"date": pl.Date, "breadth_universe_n": pl.Int64, "spy_close": pl.Float64, "qqq_close": pl.Float64},
    )
    with pytest.raises(HealthGuardError, match="Missing SPY or QQQ"):
        validate_health_guards(df_bad_spy, day, min_breadth_universe_size=1500)

    df_good = pl.DataFrame(
        {
            "date": [day],
            "breadth_universe_n": [2100],
            "spy_close": [580.0],
            "qqq_close": [500.0],
        }
    )
    res = validate_health_guards(df_good, day, min_breadth_universe_size=1500)
    assert res["breadth_universe_n"] == 2100
