"""Unit tests for the 10Y-validated Sector Swing Radar & Layer-2 L2D stock candidates."""

from __future__ import annotations

import datetime as dt
import math

import polars as pl

from config.settings import Settings
from src.analytics.swing_radar import (
    classify_market_swing_regime,
    compute_sector_swing_radar,
)


def _trading_dates(n: int, start: dt.date = dt.date(2026, 7, 1)) -> list[dt.date]:
    days: list[dt.date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += dt.timedelta(days=1)
    return days


def test_classify_market_swing_regime_all_four_states() -> None:
    # 1. Deep Oversold Flush via SPY ATR <= -2.0
    code, _, _, tone = classify_market_swing_regime(
        pct_above_20d=35.0, pct_above_50d=45.0, breadth_spread=-10.0, spy_atr_ext=-2.4, mli_pct=12.0
    )
    assert code == "DEEP_OVERSOLD_FLUSH"
    assert tone == "buy"

    # 2. Deep Oversold Flush via %>20D <= 25%
    code, _, _, _ = classify_market_swing_regime(
        pct_above_20d=22.0, pct_above_50d=35.0, breadth_spread=-13.0, spy_atr_ext=-1.2, mli_pct=15.0
    )
    assert code == "DEEP_OVERSOLD_FLUSH"

    # 3. Uptrend Breadth Pullback (Spread <= -8 & %>50D >= 45%)
    code, _, _, tone = classify_market_swing_regime(
        pct_above_20d=38.0, pct_above_50d=52.0, breadth_spread=-14.0, spy_atr_ext=-0.5, mli_pct=20.0
    )
    assert code == "UPTREND_PULLBACK"
    assert tone == "buy"

    # 4. Breadth Surge / Divergence Watch (Spread >= +8 & %>50D < 50%)
    code, _, _, tone = classify_market_swing_regime(
        pct_above_20d=54.0, pct_above_50d=42.0, breadth_spread=12.0, spy_atr_ext=0.6, mli_pct=12.5
    )
    assert code == "SPREAD_DIVERGENCE_WATCH"
    assert tone == "caution"

    # 5. Normal Rotational Regime
    code, _, _, tone = classify_market_swing_regime(
        pct_above_20d=55.0, pct_above_50d=53.0, breadth_spread=2.0, spy_atr_ext=0.8, mli_pct=21.0
    )
    assert code == "NORMAL_ROTATION"
    assert tone == "neutral"


def test_sector_swing_radar_signals_and_l2d_stock_filter() -> None:
    days = _trading_dates(20)
    target = days[-1]

    # Build a synthetic point-in-time feature panel across 4 sectors (25 stocks each = 100 stocks)
    # Technology: True Broad Leader (20/25 MLT, med_63d=+25%, pace=+3%, delta_lift > 0) -> CAUTION: Crowded Leader
    # Energy: Early Turnaround (1/25 MLT -> low lift, med_63d=-12%, med_21d=+4% -> pace=+8%) -> BUY: Early Turnaround
    # Utilities: Defensive Illusion (rising lift delta_lift >= +0.35, pace <= -1.5%, med_63d=0%, med_21d=-3%) -> AVOID: Defensive Illusion
    # Financials: Neutral baseline (6/25 MLT)
    feat_rows: list[dict[str, object]] = []
    meta_rows: list[dict[str, str]] = []

    def _add_sector(
        sector: str,
        prefix: str,
        n_stocks: int,
        mlt_now: int,
        mlt_prev: int,
        ret63_other: float,
        ret21: float,
        ret5: float,
        *,
        l2d_hero_idx: int | None = None,
    ) -> None:
        for i in range(n_stocks):
            sym = f"{prefix}{i:02d}"
            meta_rows.append({"symbol": sym, "type": "CS", "sector": sector})
            r63_now = 0.28 if i < mlt_now else ret63_other
            r63_prev = 0.25 if i < mlt_prev else -0.05
            r21_val = ret21
            r5_val = ret5
            close_val = 40.0
            sma20_val = 38.0 if r21_val > 0 else 42.0
            sma50_val = 37.0 if r63_now > 0 else 43.0
            dv_val = 30_000_000.0

            if l2d_hero_idx is not None and i == l2d_hero_idx:
                # Passes L2D: close >= $15, 20d med $Vol >= $20M, ret_63d < 15%, ret_21d > 0, ret_5d > 0, close > sma_20
                r63_now = -0.06
                r21_val = 0.08
                r5_val = 0.03
                close_val = 55.0
                sma20_val = 50.0
                dv_val = 50_000_000.0
            elif i == n_stocks - 1:
                # Penny / illiquid stock that MUST be rejected by L2D filter
                close_val = 10.0
                dv_val = 6_000_000.0

            for d in days:
                feat_rows.append(
                    {
                        "symbol": sym,
                        "date": d,
                        "open": close_val,
                        "high": close_val * 1.01,
                        "low": close_val * 0.99,
                        "close": close_val,
                        "volume": dv_val / close_val,
                        "filter_close": close_val,
                        "filter_volume": dv_val / close_val,
                        "dollar_volume": dv_val,
                        "sma_20": sma20_val,
                        "sma_50": sma50_val,
                        "ret_1d": 0.01,
                        "ret_5d": r5_val,
                        "ret_21d": r21_val,
                        "ret_63d": r63_now,
                        "ret_63d_lag21": r63_prev,
                    }
                )

    _add_sector("Technology", "TEC", 25, mlt_now=18, mlt_prev=14, ret63_other=0.10, ret21=0.11, ret5=0.02)
    _add_sector("Energy", "ENE", 25, mlt_now=1, mlt_prev=1, ret63_other=-0.12, ret21=0.04, ret5=0.02, l2d_hero_idx=5)
    _add_sector("Utilities", "UTI", 25, mlt_now=9, mlt_prev=3, ret63_other=-0.02, ret21=-0.04, ret5=-0.01)
    _add_sector("Financials", "FIN", 25, mlt_now=7, mlt_prev=10, ret63_other=0.02, ret21=0.01, ret5=0.005)

    feats_df = pl.DataFrame(feat_rows)
    tickers_df = pl.DataFrame(meta_rows)

    # Normal Rotational Regime breadth row
    breadth_normal = pl.DataFrame(
        {
            "date": [target],
            "pct_above_20d": [52.0],
            "pct_above_50d": [50.0],
            "breadth_spread": [2.0],
            "spy_atr_ext": [0.5],
            "mli_pct": [20.0],
            "dn_4pct": [90],
        }
    )

    radar = compute_sector_swing_radar(feats_df, tickers_df, breadth_normal, target, settings=Settings())
    assert radar.market_regime_code == "NORMAL_ROTATION"
    by_sec = {r.sector: r for r in radar.rows}

    assert by_sec["Energy"].archetype == "Early Turnaround"
    assert by_sec["Energy"].signal_tag == "BUY: Early Turnaround"
    assert by_sec["Energy"].etf == "XLE"
    # ENE05 has highest stock_pace (+0.08 - (-0.06)/3 = +10%) and passes L2D (>= $15, >= $20M)
    assert len(by_sec["Energy"].stock_candidates) >= 1
    assert by_sec["Energy"].stock_candidates[0].symbol == "ENE05"
    assert all(c.symbol != "ENE24" for c in by_sec["Energy"].stock_candidates)

    assert by_sec["Technology"].archetype == "True Broad Leader"
    assert by_sec["Technology"].signal_tag == "CAUTION: Crowded Leader"

    assert by_sec["Utilities"].archetype == "Defensive Illusion"
    assert by_sec["Utilities"].signal_tag == "AVOID: Defensive Illusion"

    # Now verify Deep Oversold Flush switches offense to Top-3 Lift excluding Defensive Illusion!
    breadth_flush = pl.DataFrame(
        {
            "date": [target],
            "pct_above_20d": [20.0],
            "pct_above_50d": [35.0],
            "breadth_spread": [-15.0],
            "spy_atr_ext": [-2.8],
            "mli_pct": [8.0],
            "dn_4pct": [450],
        }
    )
    radar_flush = compute_sector_swing_radar(feats_df, tickers_df, breadth_flush, target, settings=Settings())
    assert radar_flush.market_regime_code == "DEEP_OVERSOLD_FLUSH"
    by_sec_f = {r.sector: r for r in radar_flush.rows}
    assert by_sec_f["Technology"].signal_tag == "BUY: Oversold Flush"
    # Defensive Illusion MUST still be avoided even during a market flush!
    assert by_sec_f["Utilities"].signal_tag == "AVOID: Defensive Illusion"
    assert math.isclose(radar_flush.breadth_spread or 0.0, -15.0)
