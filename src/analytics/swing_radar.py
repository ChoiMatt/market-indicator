"""10-Year Validated Sector ETF Swing Radar & Layer-2 Stock Candidates.

Implements only the rules validated across the 10-year (2017-2026) real SPDR Sector ETF
stress test (`XLK`-`XLU`, 2,393 trading days) and 2026 Layer-2 stock selection audit:

1. **Deep Oversold Market Flush** (`SPY ATR Ext <= -2.0` OR `% > 20D <= 25%`):
   -> `BUY: Oversold Flush` on Top-3 Sectors by `Lift` (21d hold; 10Y t=+2.59, 64% WR, +0.35% alpha vs SPY).
2. **Early Turnaround Sector Rotation** (`archetype == "Early Turnaround"` & `DN 4% < 300`):
   -> `BUY: Early Turnaround` (21d hold; 10Y t=+3.28, 64.3% WR, +0.67% alpha vs SPY, Max DD -15.8%).
3. **Uptrend Breadth Pullback** (`Breadth Spread <= -8.0` & `% > 50D >= 45%`):
   -> `BUY: Uptrend Pullback` on Top-3 Sectors by internal `sec_breadth_spread` (15d hold; 10Y t=+2.30).
4. **Hard Avoid / Caution Guards** (validated across all 10 years):
   - `Defensive Illusion`: `AVOID: Defensive Illusion` (10Y long CAGR -0.11%, -0.37% alpha/trade).
   - `True Broad Leader`: `CAUTION: Crowded Leader` (10Y 15d chase CAGR -1.24%, -0.36% alpha/trade; trail stops).
5. **Layer-2 Stock Candidates (`L2D` Uncrowded Early-Turn Filter)**:
   `Close >= $15`, `20d median $Vol >= $20M`, `ret_63d < +15%`, `ret_21d > 0%`, `ret_5d > 0%`,
   `Close > SMA20`, ranked by `stock_pace = ret_21d - ret_63d / 3`.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any

import polars as pl

from config.settings import Settings
from src.analytics.industry import Z_THRESHOLD, classify_signal_archetype
from src.ingest.alpaca_client import BENCHMARK_ETFS

SECTOR_TO_ETF: dict[str, str] = {
    "Technology": "XLK",
    "Financials": "XLF",
    "Health Care": "XLV",
    "Industrials": "XLI",
    "Consumer Discretionary": "XLY",
    "Materials": "XLB",
    "Real Estate": "XLRE",
    "Energy": "XLE",
    "Consumer Staples": "XLP",
    "Communication Services": "XLC",
    "Utilities": "XLU",
}

SIGNAL_PRIORITY: dict[str, int] = {
    "BUY: Oversold Flush": 1,
    "BUY: Early Turnaround": 2,
    "BUY: Uptrend Pullback": 3,
    "WATCH: Early Rotation": 4,
    "Neutral": 5,
    "CAUTION: Crowded Leader": 6,
    "AVOID: Defensive Illusion": 7,
}


@dataclass(frozen=True, slots=True)
class StockCandidate:
    """Institutional Layer-2 (`L2D`) stock candidate inside a sector."""

    symbol: str
    close: float
    ret_5d: float
    ret_21d: float
    ret_63d: float
    stock_pace: float
    med_dv_20d_m: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "close": round(self.close, 2),
            "ret_5d_pct": round(self.ret_5d * 100.0, 1),
            "ret_21d_pct": round(self.ret_21d * 100.0, 1),
            "ret_63d_pct": round(self.ret_63d * 100.0, 1),
            "pace_pct": round(self.stock_pace * 100.0, 1),
            "med_dv_20d_m": round(self.med_dv_20d_m, 1),
        }


@dataclass(frozen=True, slots=True)
class SectorSwingRow:
    """Point-in-time sector swing analytics and 10Y-validated action signal."""

    sector: str
    etf: str
    base_n: int
    mlt_n: int
    lift: float
    z_score: float
    delta_lift: float | None
    med_5d: float | None
    med_21d: float | None
    med_63d: float | None
    pace: float | None
    sec_pct_20d: float | None
    sec_pct_50d: float | None
    sec_breadth_spread: float | None
    archetype: str
    signal_tag: str
    signal_note: str
    stock_candidates: tuple[StockCandidate, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sector": self.sector,
            "etf": self.etf,
            "base_n": self.base_n,
            "mlt_n": self.mlt_n,
            "lift": round(self.lift, 2),
            "z_score": round(self.z_score, 2),
            "delta_lift": round(self.delta_lift, 2) if self.delta_lift is not None else None,
            "med_5d_pct": round(self.med_5d * 100.0, 1) if self.med_5d is not None else None,
            "med_21d_pct": round(self.med_21d * 100.0, 1) if self.med_21d is not None else None,
            "med_63d_pct": round(self.med_63d * 100.0, 1) if self.med_63d is not None else None,
            "pace_pct": round(self.pace * 100.0, 1) if self.pace is not None else None,
            "sec_pct_20d": round(self.sec_pct_20d, 1) if self.sec_pct_20d is not None else None,
            "sec_pct_50d": round(self.sec_pct_50d, 1) if self.sec_pct_50d is not None else None,
            "sec_breadth_spread": round(self.sec_breadth_spread, 1) if self.sec_breadth_spread is not None else None,
            "archetype": self.archetype,
            "signal_tag": self.signal_tag,
            "signal_note": self.signal_note,
            "stock_candidates": [s.to_dict() for s in self.stock_candidates],
        }


@dataclass(frozen=True, slots=True)
class SectorSwingRadarSnapshot:
    """Complete Sector Swing Radar output for a single trading session."""

    date: dt.date
    market_regime_code: str
    market_regime_label: str
    market_regime_guidance: str
    market_regime_tone: str  # "buy", "caution", "neutral"
    breadth_spread: float | None
    pct_above_20d: float | None
    pct_above_50d: float | None
    spy_atr_ext: float | None
    dn_4pct: int
    rows: tuple[SectorSwingRow, ...]

    @property
    def active_buy_rows(self) -> list[SectorSwingRow]:
        return [r for r in self.rows if r.signal_tag.startswith("BUY:")]

    @property
    def watch_rows(self) -> list[SectorSwingRow]:
        return [r for r in self.rows if r.signal_tag.startswith("WATCH:")]

    @property
    def caution_avoid_rows(self) -> list[SectorSwingRow]:
        return [r for r in self.rows if r.signal_tag.startswith(("AVOID:", "CAUTION:"))]

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "market_regime_code": self.market_regime_code,
            "market_regime_label": self.market_regime_label,
            "market_regime_guidance": self.market_regime_guidance,
            "market_regime_tone": self.market_regime_tone,
            "breadth_spread": round(self.breadth_spread, 1) if self.breadth_spread is not None else None,
            "active_buy_etfs": [
                {"etf": r.etf, "sector": r.sector, "signal": r.signal_tag}
                for r in self.active_buy_rows
            ],
            "caution_avoid_etfs": [
                {"etf": r.etf, "sector": r.sector, "signal": r.signal_tag}
                for r in self.caution_avoid_rows
            ],
            "sectors": [r.to_dict() for r in self.rows],
        }


def classify_market_swing_regime(
    *,
    pct_above_20d: float | None,
    pct_above_50d: float | None,
    breadth_spread: float | None,
    spy_atr_ext: float | None,
    mli_pct: float | None,
) -> tuple[str, str, str, str]:
    """Classify the market into 10Y-validated swing regimes.

    Returns `(code, label, guidance, tone)`.
    """
    is_flush = (spy_atr_ext is not None and spy_atr_ext <= -2.0) or (
        pct_above_20d is not None and pct_above_20d <= 25.0
    )
    if is_flush:
        return (
            "DEEP_OVERSOLD_FLUSH",
            "Deep Oversold Flush",
            "SPY ATR <= -2.0 or %>20D <= 25%. 10Y validated offense: buy Top-3 Lift Sector ETFs (21d hold; 10Y t=+2.59, 64% WR, +0.35% alpha vs SPY). Exclude Defensive Illusion.",
            "buy",
        )

    if breadth_spread is not None and breadth_spread <= -8.0 and (pct_above_50d is not None and pct_above_50d >= 45.0):
        return (
            "UPTREND_PULLBACK",
            "Uptrend Breadth Pullback",
            "Breadth Spread <= -8 pp inside healthy intermediate trend (%>50D >= 45%). 10Y validated dip zone (t=+2.37): favor Early Turnaround or Top Sector-Spread ETFs (15-21d).",
            "buy",
        )

    if breadth_spread is not None and breadth_spread >= 8.0 and (pct_above_50d is not None and pct_above_50d < 50.0):
        mli_note = (
            f"MLI is low ({mli_pct:.1f}%) — watch for distribution trap if MLI stalls; "
            if mli_pct is not None and mli_pct <= 15.0
            else ""
        )
        return (
            "SPREAD_DIVERGENCE_WATCH",
            "Breadth Surge / Divergence Watch",
            f"Breadth Spread >= +8 pp while %>50D < 50%. {mli_note}Historically U-shaped (V-bottom thrust in bull recoveries, distribution trap if leadership weakens). Avoid chasing crowded leaders; stick to Early Turnaround setups.",
            "caution",
        )

    return (
        "NORMAL_ROTATION",
        "Normal Rotational Regime",
        "No market-wide flush. Focus selectively on Early Turnaround Sector ETFs (21d hold; 10Y t=+3.28, 64.3% WR, +0.67% alpha vs SPY, Max DD -15.8%). Avoid chasing True Broad Leaders & Defensive Illusions.",
        "neutral",
    )


def _compute_l2d_stock_candidates(
    features_df: pl.DataFrame,
    meta: pl.DataFrame,
    target_date: dt.date,
    *,
    top_k: int = 3,
) -> dict[str, tuple[StockCandidate, ...]]:
    """Compute Top-K institutional `L2D` uncrowded early-turnaround stock candidates per sector.

    Criteria (validated in 2026 Layer-2 study: +15.42% net, +0.77% alpha vs Sector ETF):
    - `close >= $15` and `20d median $Vol >= $20M` (strictly `<= target_date`)
    - `ret_63d < +15%` (not already crowded/extended)
    - `ret_21d > 0%`, `ret_5d > 0%`, `close > sma_20` (confirmed turn)
    - Ranked by highest `stock_pace = ret_21d - ret_63d / 3`
    """
    recent_dates = (
        features_df.filter(pl.col("date") <= target_date)
        .select("date")
        .unique()
        .sort("date")
        .tail(20)["date"]
        .to_list()
    )
    if not recent_dates:
        return {}

    min_window_date = recent_dates[0]
    window_df = features_df.filter(
        (pl.col("date") >= min_window_date) & (pl.col("date") <= target_date)
    )
    dv_agg = (
        window_df.group_by("symbol")
        .agg(
            pl.col("dollar_volume").median().alias("med_dv_20d"),
            pl.col("close").min().alias("min_close_20d"),
            pl.len().alias("_n20"),
        )
        .filter((pl.col("_n20") >= min(10, len(recent_dates))) & (pl.col("med_dv_20d") >= 20_000_000.0) & (pl.col("min_close_20d") >= 15.0))
    )
    if dv_agg.is_empty():
        return {}

    day_stocks = (
        features_df.filter(pl.col("date") == target_date)
        .join(meta, on="symbol", how="inner")
        .join(dv_agg, on="symbol", how="inner")
        .filter(
            pl.col("ret_63d").is_not_null()
            & pl.col("ret_21d").is_not_null()
            & pl.col("ret_5d").is_not_null()
            & pl.col("sma_20").is_not_null()
            & (pl.col("ret_63d") < 0.15)
            & (pl.col("ret_21d") > 0.0)
            & (pl.col("ret_5d") > 0.0)
            & (pl.col("close") > pl.col("sma_20"))
        )
        .with_columns((pl.col("ret_21d") - pl.col("ret_63d") / 3.0).alias("stock_pace"))
        .sort(["sector", "stock_pace"], descending=[False, True])
    )
    if day_stocks.is_empty():
        return {}

    out: dict[str, list[StockCandidate]] = {}
    for rec in day_stocks.to_dicts():
        sec = str(rec["sector"])
        lst = out.setdefault(sec, [])
        if len(lst) >= top_k:
            continue
        lst.append(
            StockCandidate(
                symbol=str(rec["symbol"]),
                close=float(rec["close"]),
                ret_5d=float(rec["ret_5d"]),
                ret_21d=float(rec["ret_21d"]),
                ret_63d=float(rec["ret_63d"]),
                stock_pace=float(rec["stock_pace"]),
                med_dv_20d_m=float(rec["med_dv_20d"]) / 1_000_000.0,
            )
        )
    return {k: tuple(v) for k, v in out.items()}


def compute_sector_swing_radar(
    features_df: pl.DataFrame,
    tickers_df: pl.DataFrame,
    daily_breadth_df: pl.DataFrame,
    target_date: dt.date,
    *,
    settings: Settings | None = None,
    top_k_stocks: int = 3,
) -> SectorSwingRadarSnapshot:
    """Compute the live 11-Sector Swing Radar snapshot on `target_date`."""
    cfg = settings or Settings()

    # Extract latest market breadth row for `target_date`
    b_row_df = daily_breadth_df.filter(pl.col("date") == target_date)
    if b_row_df.is_empty():
        b_row_df = daily_breadth_df.filter(pl.col("date") <= target_date).sort("date").tail(1)
    b_dict = b_row_df.to_dicts()[0] if not b_row_df.is_empty() else {}

    p20 = float(b_dict["pct_above_20d"]) if b_dict.get("pct_above_20d") is not None else None
    p50 = float(b_dict["pct_above_50d"]) if b_dict.get("pct_above_50d") is not None else None
    b_spread = (
        float(b_dict["breadth_spread"])
        if b_dict.get("breadth_spread") is not None
        else ((p20 - p50) if (p20 is not None and p50 is not None) else None)
    )
    spy_atr = float(b_dict["spy_atr_ext"]) if b_dict.get("spy_atr_ext") is not None else None
    mli_pct = float(b_dict["mli_pct"]) if b_dict.get("mli_pct") is not None else None
    dn_4pct = int(b_dict.get("dn_4pct") or 0)

    regime_code, regime_label, regime_guidance, regime_tone = classify_market_swing_regime(
        pct_above_20d=p20,
        pct_above_50d=p50,
        breadth_spread=b_spread,
        spy_atr_ext=spy_atr,
        mli_pct=mli_pct,
    )

    if "sector" not in tickers_df.columns:
        return SectorSwingRadarSnapshot(
            date=target_date,
            market_regime_code=regime_code,
            market_regime_label=regime_label,
            market_regime_guidance=regime_guidance,
            market_regime_tone=regime_tone,
            breadth_spread=b_spread,
            pct_above_20d=p20,
            pct_above_50d=p50,
            spy_atr_ext=spy_atr,
            dn_4pct=dn_4pct,
            rows=(),
        )

    meta = (
        tickers_df.select(["symbol", "type", "sector"])
        .filter(
            pl.col("type").is_in(["CS", "ADRC"])
            & ~pl.col("symbol").is_in(list(BENCHMARK_ETFS))
            & pl.col("sector").is_not_null()
            & (pl.col("sector") != "Unclassified")
            & pl.col("sector").is_in(list(SECTOR_TO_ETF.keys()))
        )
        .unique(subset=["symbol"], keep="last")
        .select(["symbol", "sector"])
    )

    day_eq = features_df.filter(pl.col("date") == target_date).join(meta, on="symbol", how="inner")
    if day_eq.is_empty():
        return SectorSwingRadarSnapshot(
            date=target_date,
            market_regime_code=regime_code,
            market_regime_label=regime_label,
            market_regime_guidance=regime_guidance,
            market_regime_tone=regime_tone,
            breadth_spread=b_spread,
            pct_above_20d=p20,
            pct_above_50d=p50,
            spy_atr_ext=spy_atr,
            dn_4pct=dn_4pct,
            rows=(),
        )

    # 1. Sector Breadth (U_breadth: Close >= $5, Vol >= 300k)
    u_b = day_eq.filter(
        (pl.col("filter_close") >= cfg.min_price)
        & (pl.col("filter_volume") >= cfg.min_breadth_volume)
    )
    sec_breadth_map: dict[str, dict[str, float | None]] = {}
    if not u_b.is_empty():
        sb = u_b.group_by("sector").agg(
            ((pl.col("close") > pl.col("sma_20")).filter(pl.col("sma_20").is_not_null()).mean() * 100.0).alias("sec_pct_20d"),
            ((pl.col("close") > pl.col("sma_50")).filter(pl.col("sma_50").is_not_null()).mean() * 100.0).alias("sec_pct_50d"),
        )
        for rec in sb.to_dicts():
            sp20 = float(rec["sec_pct_20d"]) if rec["sec_pct_20d"] is not None else None
            sp50 = float(rec["sec_pct_50d"]) if rec["sec_pct_50d"] is not None else None
            sec_breadth_map[str(rec["sector"])] = {
                "sec_pct_20d": sp20,
                "sec_pct_50d": sp50,
                "sec_breadth_spread": (sp20 - sp50) if (sp20 is not None and sp50 is not None) else None,
            }

    # 2. Sector Momentum (U_mom: Close >= $5, $Vol >= $5M, valid ret_63d)
    u_m = (
        day_eq.filter(
            (pl.col("filter_close") >= cfg.min_price)
            & (pl.col("dollar_volume") >= cfg.min_momentum_dollar_volume)
            & pl.col("ret_63d").is_not_null()
        )
        .with_columns(
            (pl.col("ret_63d") >= cfg.momentum_return_threshold).alias("is_mlt_now"),
            pl.when(pl.col("ret_63d_lag21").is_not_null())
            .then(pl.col("ret_63d_lag21") >= cfg.momentum_return_threshold)
            .otherwise(None)
            .alias("is_mlt_prev"),
        )
    )
    if u_m.is_empty():
        return SectorSwingRadarSnapshot(
            date=target_date,
            market_regime_code=regime_code,
            market_regime_label=regime_label,
            market_regime_guidance=regime_guidance,
            market_regime_tone=regime_tone,
            breadth_spread=b_spread,
            pct_above_20d=p20,
            pct_above_50d=p50,
            spy_atr_ext=spy_atr,
            dn_4pct=dn_4pct,
            rows=(),
        )

    mkt_n = u_m.height
    mkt_k = int(u_m["is_mlt_now"].sum())
    mkt_p0 = (mkt_k / float(mkt_n)) if mkt_n > 0 else 0.0

    # Fixed-cohort sector Δlift
    u_fix = u_m.filter(pl.col("ret_63d_lag21").is_not_null())
    fp0_now = (float(u_fix["is_mlt_now"].sum()) / u_fix.height) if u_fix.height > 0 else 0.0
    fp0_prev = (float(u_fix["is_mlt_prev"].sum()) / u_fix.height) if u_fix.height > 0 else 0.0
    dlift_map: dict[str, float] = {}
    if u_fix.height > 0:
        for rec in (
            u_fix.group_by("sector")
            .agg(
                pl.col("is_mlt_now").mean().alias("fp_now"),
                pl.col("is_mlt_prev").mean().alias("fp_prev"),
            )
            .to_dicts()
        ):
            l_now = (float(rec["fp_now"]) / fp0_now) if fp0_now > 0 else 0.0
            l_prev = (float(rec["fp_prev"]) / fp0_prev) if fp0_prev > 0 else 0.0
            dlift_map[str(rec["sector"])] = l_now - l_prev

    # Layer-2 L2D stock candidates
    stock_cands_map = _compute_l2d_stock_candidates(features_df, meta, target_date, top_k=top_k_stocks)

    # Raw sector metrics
    raw_rows: list[dict[str, Any]] = []
    sec_grp = u_m.group_by("sector").agg(
        pl.len().cast(pl.Int64).alias("base_n"),
        pl.col("is_mlt_now").sum().cast(pl.Int64).alias("mlt_n"),
        pl.col("ret_5d").median().alias("med_5d"),
        pl.col("ret_21d").median().alias("med_21d"),
        pl.col("ret_63d").median().alias("med_63d"),
    )
    for rec in sec_grp.to_dicts():
        sec = str(rec["sector"])
        n_i = int(rec["base_n"])
        k_i = int(rec["mlt_n"])
        p_i = (k_i / float(n_i)) if n_i > 0 else 0.0
        lift = (p_i / mkt_p0) if mkt_p0 > 0 else 0.0
        if 0.0 < mkt_p0 < 1.0 and n_i > 0:
            z = (k_i - n_i * mkt_p0) / math.sqrt(n_i * mkt_p0 * (1.0 - mkt_p0))
        else:
            z = 0.0
        m5 = float(rec["med_5d"]) if rec["med_5d"] is not None else None
        m21 = float(rec["med_21d"]) if rec["med_21d"] is not None else None
        m63 = float(rec["med_63d"]) if rec["med_63d"] is not None else None
        pace = (m21 - m63 / 3.0) if (m21 is not None and m63 is not None) else None
        dl = dlift_map.get(sec)
        arch = classify_signal_archetype(
            lift=lift,
            z_score=z,
            med_63d=m63,
            med_21d=m21,
            delta_lift=dl,
            pace=pace,
        )
        sb_info = sec_breadth_map.get(sec, {})
        raw_rows.append(
            {
                "sector": sec,
                "etf": SECTOR_TO_ETF[sec],
                "base_n": n_i,
                "mlt_n": k_i,
                "lift": lift,
                "z_score": z,
                "delta_lift": dl,
                "med_5d": m5,
                "med_21d": m21,
                "med_63d": m63,
                "pace": pace,
                "sec_pct_20d": sb_info.get("sec_pct_20d"),
                "sec_pct_50d": sb_info.get("sec_pct_50d"),
                "sec_breadth_spread": sb_info.get("sec_breadth_spread"),
                "archetype": arch,
            }
        )

    # Determine Top-3 sectors for market-regime-triggered setups
    flush_top3: set[str] = set()
    if regime_code == "DEEP_OVERSOLD_FLUSH":
        elig = [r for r in raw_rows if r["archetype"] != "Defensive Illusion"]
        elig.sort(key=lambda r: r["lift"], reverse=True)
        flush_top3 = {r["sector"] for r in elig[:3]}

    pullback_top3: set[str] = set()
    if regime_code == "UPTREND_PULLBACK":
        elig = [
            r
            for r in raw_rows
            if r["archetype"] not in ("Defensive Illusion", "True Broad Leader")
            and r["sec_breadth_spread"] is not None
        ]
        elig.sort(key=lambda r: float(r["sec_breadth_spread"]), reverse=True)
        pullback_top3 = {r["sector"] for r in elig[:3]}

    # Assign final 10Y-validated swing signal tag & note to each sector
    swing_rows: list[SectorSwingRow] = []
    for r in raw_rows:
        sec = r["sector"]
        arch = r["archetype"]
        if arch == "Defensive Illusion":
            tag = "AVOID: Defensive Illusion"
            note = "Hard avoid (10Y CAGR -0.11%, -0.37% alpha/trade)."
        elif sec in flush_top3:
            tag = "BUY: Oversold Flush"
            note = "Top-3 Lift leader on market flush (21d; 10Y t=+2.59, +0.35% alpha)."
        elif arch == "Early Turnaround" and dn_4pct < 300:
            tag = "BUY: Early Turnaround"
            note = "10Y #1 proven alpha (21d; t=+3.28, 64% WR, +0.67% alpha vs SPY)."
        elif arch == "Early Turnaround" and dn_4pct >= 300:
            tag = "WATCH: Early Rotation"
            note = f"Early Turnaround setup paused by heavy selling (DN 4% = {dn_4pct} >= 300); wait for selling pressure to ease."
        elif sec in pullback_top3:
            tag = "BUY: Uptrend Pullback"
            note = "Top internal breadth recovery during uptrend dip (15d; 10Y t=+2.30)."
        elif arch == "True Broad Leader":
            tag = "CAUTION: Crowded Leader"
            note = "Do not chase fresh 2-3wk longs (10Y 15d CAGR -1.24%); trail stops."
        elif (
            r["lift"] <= 0.85
            and r["med_63d"] is not None
            and r["med_63d"] < 0.0
            and r["pace"] is not None
            and r["pace"] >= 0.015
            and r["med_5d"] is not None
            and r["med_5d"] > 0.0
            and dn_4pct < 300
        ):
            tag = "WATCH: Early Rotation"
            note = "Uncrowded + fresh pace acceleration; emerging turnaround candidate."
        elif r["z_score"] > Z_THRESHOLD:
            tag = "Neutral"
            note = "Moderate leadership; hold existing, wait for pullback."
        else:
            tag = "Neutral"
            note = "No active swing trigger."

        swing_rows.append(
            SectorSwingRow(
                sector=sec,
                etf=r["etf"],
                base_n=r["base_n"],
                mlt_n=r["mlt_n"],
                lift=r["lift"],
                z_score=r["z_score"],
                delta_lift=r["delta_lift"],
                med_5d=r["med_5d"],
                med_21d=r["med_21d"],
                med_63d=r["med_63d"],
                pace=r["pace"],
                sec_pct_20d=r["sec_pct_20d"],
                sec_pct_50d=r["sec_pct_50d"],
                sec_breadth_spread=r["sec_breadth_spread"],
                archetype=arch,
                signal_tag=tag,
                signal_note=note,
                stock_candidates=stock_cands_map.get(sec, ()),
            )
        )

    swing_rows.sort(
        key=lambda row: (
            SIGNAL_PRIORITY.get(row.signal_tag, 5),
            -(row.pace if row.pace is not None else -999.0),
        )
    )

    return SectorSwingRadarSnapshot(
        date=target_date,
        market_regime_code=regime_code,
        market_regime_label=regime_label,
        market_regime_guidance=regime_guidance,
        market_regime_tone=regime_tone,
        breadth_spread=b_spread,
        pct_above_20d=p20,
        pct_above_50d=p50,
        spy_atr_ext=spy_atr,
        dn_4pct=dn_4pct,
        rows=tuple(swing_rows),
    )
