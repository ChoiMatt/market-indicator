"""Market breadth, 4% Momentum Pulse, ATR extension, and Momentum Leader % (Sections 1-3)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import polars as pl

from config.settings import Settings
from src.analytics.features import compute_benchmark_atr_extension, compute_stock_features
from src.ingest.alpaca_client import BENCHMARK_ETFS

# 10-year reference benchmarks from the Kelileo CUP specification (used when local
# history has fewer than 252 trading days so initial 120d bootstrap bands remain meaningful).
REFERENCE_10Y_MLI_BANDS: dict[str, float] = {
    "p05": 4.1,
    "p10": 6.3,
    "p50": 15.4,
    "p90": 31.1,
    "p95": 39.4,
}


@dataclass(frozen=True, slots=True)
class MliPercentileBands:
    p05: float
    p10: float
    p50: float
    p90: float
    p95: float
    sample_days: int
    source: str  # "empirical" or "reference_10y"
    empirical_p05: float | None = None
    empirical_p50: float | None = None
    empirical_p95: float | None = None

    def to_dict(self) -> dict[str, float | int | str | None]:
        return {
            "p05": round(self.p05, 2),
            "p10": round(self.p10, 2),
            "p50": round(self.p50, 2),
            "p90": round(self.p90, 2),
            "p95": round(self.p95, 2),
            "sample_days": self.sample_days,
            "source": self.source,
            "empirical_p05": round(self.empirical_p05, 2) if self.empirical_p05 is not None else None,
            "empirical_p50": round(self.empirical_p50, 2) if self.empirical_p50 is not None else None,
            "empirical_p95": round(self.empirical_p95, 2) if self.empirical_p95 is not None else None,
        }


class HealthGuardError(RuntimeError):
    """Raised when pre-publish data completeness assertions fail."""


def compute_daily_breadth(
    bars_df: pl.DataFrame,
    tickers_df: pl.DataFrame,
    sp500_df: pl.DataFrame | None = None,
    *,
    settings: Settings | None = None,
    features_df: pl.DataFrame | None = None,
    is_prelim: bool = False,
) -> pl.DataFrame:
    """Compute the full Daily Breadth, 4% Pulse, ATR Extension, and Momentum Leader % table.

    Applies two distinct stock universes strictly on US Common Stocks (`CS`) + ADRs (`ADRC`):
    - Breadth Universe `U_breadth`: `filter_close >= $5.00` AND `filter_volume >= 300,000`
    - Momentum Universe `U_mom`: `filter_close >= $5.00` AND `dollar_volume >= $5,000,000`
      AND valid 63-trading-day return (`ret_63d IS NOT NULL`).
    """
    cfg = settings or Settings()
    feats = features_df if features_df is not None else compute_stock_features(bars_df)

    # Restrict equity calculations strictly to CS / ADRC stocks (exclude ETFs like SPY/QQQ)
    equity_meta = tickers_df.filter(
        pl.col("type").is_in(["CS", "ADRC"]) & ~pl.col("symbol").is_in(list(BENCHMARK_ETFS))
    ).select(["symbol"])
    eq_feats = feats.join(equity_meta, on="symbol", how="inner")

    if eq_feats.is_empty():
        return pl.DataFrame(
            schema={
                "date": pl.Date,
                "sp500_close": pl.Float64,
                "sp500_chg_pct": pl.Float64,
                "sp500_is_proxy": pl.Boolean,
                "up_4pct": pl.Int64,
                "dn_4pct": pl.Int64,
                "sum_up_10d": pl.Int64,
                "sum_dn_10d": pl.Int64,
                "ratio_10d": pl.Float64,
                "pct_above_20d": pl.Float64,
                "pct_above_50d": pl.Float64,
                "breadth_spread": pl.Float64,
                "breadth_universe_n": pl.Int64,
                "spy_close": pl.Float64,
                "spy_atr_ext": pl.Float64,
                "qqq_close": pl.Float64,
                "qqq_atr_ext": pl.Float64,
                "mom_universe_n": pl.Int64,
                "mlt_n": pl.Int64,
                "mli_pct": pl.Float64,
                "is_prelim": pl.Boolean,
            }
        )

    # 1. Breadth Universe U_breadth
    u_breadth = eq_feats.filter(
        (pl.col("filter_close") >= cfg.min_price)
        & (pl.col("filter_volume") >= cfg.min_breadth_volume)
    )
    breadth_daily = (
        u_breadth.group_by("date")
        .agg(
            pl.len().cast(pl.Int64).alias("breadth_universe_n"),
            (pl.col("ret_1d") >= cfg.pulse_return_threshold)
            .fill_null(False)
            .sum()
            .cast(pl.Int64)
            .alias("up_4pct"),
            (pl.col("ret_1d") <= -cfg.pulse_return_threshold)
            .fill_null(False)
            .sum()
            .cast(pl.Int64)
            .alias("dn_4pct"),
            # Exclude recent IPOs (< 20 / < 50 trading days) from both numerator and denominator
            (
                (pl.col("close") > pl.col("sma_20"))
                .filter(pl.col("sma_20").is_not_null())
                .mean()
                * 100.0
            ).alias("pct_above_20d"),
            (
                (pl.col("close") > pl.col("sma_50"))
                .filter(pl.col("sma_50").is_not_null())
                .mean()
                * 100.0
            ).alias("pct_above_50d"),
        )
        .sort("date")
    )

    # 10-Day Ratio = sum_{k=0..9} UP4%_{t-k} / sum_{k=0..9} DN4%_{t-k}
    # Breadth Spread = (% > 20D) - (% > 50D)
    breadth_daily = breadth_daily.with_columns(
        (pl.col("pct_above_20d") - pl.col("pct_above_50d")).alias("breadth_spread"),
        pl.col("up_4pct").rolling_sum(window_size=10, min_samples=10).alias("sum_up_10d"),
        pl.col("dn_4pct").rolling_sum(window_size=10, min_samples=10).alias("sum_dn_10d"),
    ).with_columns(
        pl.when(pl.col("sum_dn_10d").is_not_null() & (pl.col("sum_dn_10d") > 0))
        .then(pl.col("sum_up_10d").cast(pl.Float64) / pl.col("sum_dn_10d").cast(pl.Float64))
        .otherwise(None)
        .alias("ratio_10d")
    )

    # 2. Momentum Universe U_mom (requires >= 63 prior trading days so ret_63d exists)
    u_mom = eq_feats.filter(
        (pl.col("filter_close") >= cfg.min_price)
        & (pl.col("dollar_volume") >= cfg.min_momentum_dollar_volume)
        & pl.col("ret_63d").is_not_null()
    )
    mom_daily = (
        u_mom.group_by("date")
        .agg(
            pl.len().cast(pl.Int64).alias("mom_universe_n"),
            (pl.col("ret_63d") >= cfg.momentum_return_threshold)
            .sum()
            .cast(pl.Int64)
            .alias("mlt_n"),
        )
        .with_columns(
            pl.when(pl.col("mom_universe_n") > 0)
            .then(pl.col("mlt_n").cast(pl.Float64) / pl.col("mom_universe_n").cast(pl.Float64) * 100.0)
            .otherwise(None)
            .alias("mli_pct")
        )
        .sort("date")
    )

    # 3. Benchmark ETF ATR Extensions (SPY & QQQ)
    spy_df = compute_benchmark_atr_extension(bars_df, "SPY").select(
        ["date", "spy_close", "spy_atr_ext"]
    )
    qqq_df = compute_benchmark_atr_extension(bars_df, "QQQ").select(
        ["date", "qqq_close", "qqq_atr_ext"]
    )

    # 4. Combine daily series
    combined = (
        breadth_daily.join(mom_daily, on="date", how="left")
        .join(spy_df, on="date", how="left")
        .join(qqq_df, on="date", how="left")
        .sort("date")
    )

    # 5. Join official FRED S&P 500 close + graceful SPY-return proxy for Pass 1 prelim runs
    if sp500_df is not None and not sp500_df.is_empty():
        sp_clean = (
            sp500_df.select(["date", pl.col("close").cast(pl.Float64).alias("sp500_raw")])
            .unique(subset=["date"], keep="last")
            .sort("date")
        )
        combined = combined.join(sp_clean, on="date", how="left")
    else:
        combined = combined.with_columns(pl.lit(None, dtype=pl.Float64).alias("sp500_raw"))

    # If the latest row(s) don't yet have FRED SP500 (e.g., 16:20 ET Pass 1), estimate cleanly
    # from previous official SP500 * (1 + SPY daily return) and mark `sp500_is_proxy = True`.
    dates = combined["date"].to_list()
    sp_raw = combined["sp500_raw"].to_list()
    spy_closes = combined["spy_close"].to_list()
    sp_filled: list[float | None] = []
    sp_proxy_flags: list[bool] = []
    sp_chg_pcts: list[float | None] = []

    for i in range(len(dates)):
        val = sp_raw[i]
        is_proxy = False
        if val is None and i > 0 and sp_filled[i - 1] is not None:
            if spy_closes[i] is not None and spy_closes[i - 1] is not None and spy_closes[i - 1] > 0:
                spy_ret = (spy_closes[i] / spy_closes[i - 1]) - 1.0
                val = sp_filled[i - 1] * (1.0 + spy_ret)
                is_proxy = True
        sp_filled.append(val)
        sp_proxy_flags.append(is_proxy)
        if i > 0 and val is not None and sp_filled[i - 1] is not None and sp_filled[i - 1] > 0:
            sp_chg_pcts.append(((val / sp_filled[i - 1]) - 1.0) * 100.0)
        else:
            sp_chg_pcts.append(None)

    combined = combined.drop("sp500_raw").with_columns(
        pl.Series("sp500_close", sp_filled, dtype=pl.Float64),
        pl.Series("sp500_chg_pct", sp_chg_pcts, dtype=pl.Float64),
        pl.Series("sp500_is_proxy", sp_proxy_flags, dtype=pl.Boolean),
        pl.lit(is_prelim).alias("is_prelim"),
    )

    return combined.select(
        [
            "date",
            "sp500_close",
            "sp500_chg_pct",
            "sp500_is_proxy",
            "up_4pct",
            "dn_4pct",
            "sum_up_10d",
            "sum_dn_10d",
            "ratio_10d",
            "pct_above_20d",
            "pct_above_50d",
            "breadth_spread",
            "breadth_universe_n",
            "spy_close",
            "spy_atr_ext",
            "qqq_close",
            "qqq_atr_ext",
            "mom_universe_n",
            "mlt_n",
            "mli_pct",
            "is_prelim",
        ]
    ).sort("date")


def compute_mli_percentile_bands(
    daily_breadth_df: pl.DataFrame,
    *,
    min_empirical_days: int = 252,
) -> MliPercentileBands:
    """Compute historical 5/10/50/90/95th percentile bands for Momentum Leader %.

    Uses empirical historical percentiles when at least `min_empirical_days` valid
    sessions exist; otherwise displays the 10-year reference benchmark bands while
    still recording empirical diagnostics transparently.
    """
    valid = (
        daily_breadth_df.filter(pl.col("mli_pct").is_not_null())["mli_pct"]
        .to_numpy()
        .astype(np.float64)
        if not daily_breadth_df.is_empty() and "mli_pct" in daily_breadth_df.columns
        else np.array([], dtype=np.float64)
    )
    n = int(len(valid))
    if n == 0:
        return MliPercentileBands(
            p05=REFERENCE_10Y_MLI_BANDS["p05"],
            p10=REFERENCE_10Y_MLI_BANDS["p10"],
            p50=REFERENCE_10Y_MLI_BANDS["p50"],
            p90=REFERENCE_10Y_MLI_BANDS["p90"],
            p95=REFERENCE_10Y_MLI_BANDS["p95"],
            sample_days=0,
            source="reference_10y",
        )

    q05, q10, q50, q90, q95 = [float(x) for x in np.percentile(valid, [5, 10, 50, 90, 95])]
    if n >= min_empirical_days:
        return MliPercentileBands(
            p05=q05,
            p10=q10,
            p50=q50,
            p90=q90,
            p95=q95,
            sample_days=n,
            source="empirical",
            empirical_p05=q05,
            empirical_p50=q50,
            empirical_p95=q95,
        )

    return MliPercentileBands(
        p05=REFERENCE_10Y_MLI_BANDS["p05"],
        p10=REFERENCE_10Y_MLI_BANDS["p10"],
        p50=REFERENCE_10Y_MLI_BANDS["p50"],
        p90=REFERENCE_10Y_MLI_BANDS["p90"],
        p95=REFERENCE_10Y_MLI_BANDS["p95"],
        sample_days=n,
        source="reference_10y",
        empirical_p05=q05,
        empirical_p50=q50,
        empirical_p95=q95,
    )


def validate_health_guards(
    daily_breadth_df: pl.DataFrame,
    target_date: dt.date,
    *,
    min_breadth_universe_size: int = 1500,
) -> dict[str, object]:
    """Assert target-date data completeness before publishing reports."""
    row_df = daily_breadth_df.filter(pl.col("date") == target_date)
    if row_df.is_empty():
        raise HealthGuardError(f"No breadth record computed for target date {target_date}.")
    row = row_df.to_dicts()[0]
    u_n = int(row.get("breadth_universe_n") or 0)
    if u_n < min_breadth_universe_size:
        raise HealthGuardError(
            f"Breadth universe too small on {target_date}: {u_n} < {min_breadth_universe_size}."
        )
    if row.get("spy_close") is None or row.get("qqq_close") is None:
        raise HealthGuardError(
            f"Missing SPY or QQQ benchmark bar on {target_date} "
            f"(spy={row.get('spy_close')}, qqq={row.get('qqq_close')})."
        )
    return row
