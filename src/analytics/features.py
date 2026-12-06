"""Rolling technical features via DuckDB SQL + exact Wilder ATR14 / EMA50 calculations."""

from __future__ import annotations

import duckdb
import numpy as np
import polars as pl


def compute_stock_features(bars_df: pl.DataFrame) -> pl.DataFrame:
    """Compute per-symbol rolling windows and multi-horizon returns via DuckDB.

    Columns added:
    - `filter_close`: unadjusted close if stored, else split-adjusted close
    - `filter_volume`: unadjusted volume if stored, else split-adjusted volume
    - `dollar_volume`: `close * volume` (invariant under stock splits)
    - `ret_1d`: 1-trading-day split-adjusted return (requires gap <= 12 calendar days)
    - `sma_20`, `sma_50`: inclusive 20-day / 50-day simple moving averages (NULL until full window)
    - `ret_5d`, `ret_21d`, `ret_63d`: split-adjusted 5/21/63-trading-day returns
    - `ret_63d_lag21`: split-adjusted 63-trading-day return as of `t - 21` (`C_{t-21} / C_{t-84} - 1`)
    """
    if bars_df.is_empty():
        return pl.DataFrame(
            schema={
                "symbol": pl.Utf8,
                "date": pl.Date,
                "open": pl.Float64,
                "high": pl.Float64,
                "low": pl.Float64,
                "close": pl.Float64,
                "volume": pl.Float64,
                "filter_close": pl.Float64,
                "filter_volume": pl.Float64,
                "dollar_volume": pl.Float64,
                "ret_1d": pl.Float64,
                "sma_20": pl.Float64,
                "sma_50": pl.Float64,
                "ret_5d": pl.Float64,
                "ret_21d": pl.Float64,
                "ret_63d": pl.Float64,
                "ret_63d_lag21": pl.Float64,
            }
        )

    work_df = bars_df
    if "raw_close" not in work_df.columns:
        work_df = work_df.with_columns(pl.col("close").alias("raw_close"))
    if "raw_volume" not in work_df.columns:
        work_df = work_df.with_columns(pl.col("volume").alias("raw_volume"))

    arrow_in = work_df.select(
        ["symbol", "date", "open", "high", "low", "close", "volume", "raw_close", "raw_volume"]
    ).to_arrow()

    con = duckdb.connect(database=":memory:")
    try:
        con.register("bars_in", arrow_in)
        rel = con.sql(
            """
            WITH ordered AS (
                SELECT
                    symbol,
                    CAST(date AS DATE) AS date,
                    CAST(open AS DOUBLE) AS open,
                    CAST(high AS DOUBLE) AS high,
                    CAST(low AS DOUBLE) AS low,
                    CAST(close AS DOUBLE) AS close,
                    CAST(volume AS DOUBLE) AS volume,
                    CAST(COALESCE(raw_close, close) AS DOUBLE) AS filter_close,
                    CAST(COALESCE(raw_volume, volume) AS DOUBLE) AS filter_volume,
                    CAST(close * volume AS DOUBLE) AS dollar_volume,
                    ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date) AS rn,
                    LAG(close, 1) OVER (PARTITION BY symbol ORDER BY date) AS prev_close,
                    LAG(CAST(date AS DATE), 1) OVER (PARTITION BY symbol ORDER BY date) AS prev_date,
                    LAG(close, 5) OVER (PARTITION BY symbol ORDER BY date) AS close_lag5,
                    LAG(close, 21) OVER (PARTITION BY symbol ORDER BY date) AS close_lag21,
                    LAG(close, 63) OVER (PARTITION BY symbol ORDER BY date) AS close_lag63,
                    LAG(close, 84) OVER (PARTITION BY symbol ORDER BY date) AS close_lag84,
                    AVG(close) OVER (
                        PARTITION BY symbol ORDER BY date
                        ROWS BETWEEN 19 PRECEDING AND CURRENT ROW
                    ) AS raw_sma_20,
                    AVG(close) OVER (
                        PARTITION BY symbol ORDER BY date
                        ROWS BETWEEN 49 PRECEDING AND CURRENT ROW
                    ) AS raw_sma_50
                FROM bars_in
            )
            SELECT
                symbol,
                date,
                open,
                high,
                low,
                close,
                volume,
                filter_close,
                filter_volume,
                dollar_volume,
                CASE
                    WHEN prev_close IS NOT NULL
                         AND prev_close > 0
                         AND prev_date IS NOT NULL
                         AND (date - prev_date) <= 12
                    THEN (close / prev_close) - 1.0
                    ELSE NULL
                END AS ret_1d,
                CASE WHEN rn >= 20 THEN raw_sma_20 ELSE NULL END AS sma_20,
                CASE WHEN rn >= 50 THEN raw_sma_50 ELSE NULL END AS sma_50,
                CASE
                    WHEN close_lag5 IS NOT NULL AND close_lag5 > 0
                    THEN (close / close_lag5) - 1.0
                    ELSE NULL
                END AS ret_5d,
                CASE
                    WHEN close_lag21 IS NOT NULL AND close_lag21 > 0
                    THEN (close / close_lag21) - 1.0
                    ELSE NULL
                END AS ret_21d,
                CASE
                    WHEN close_lag63 IS NOT NULL AND close_lag63 > 0
                    THEN (close / close_lag63) - 1.0
                    ELSE NULL
                END AS ret_63d,
                CASE
                    WHEN close_lag21 IS NOT NULL AND close_lag84 IS NOT NULL AND close_lag84 > 0
                    THEN (close_lag21 / close_lag84) - 1.0
                    ELSE NULL
                END AS ret_63d_lag21
            FROM ordered
            ORDER BY symbol, date
            """
        )
        arrow_out = rel.to_arrow_table() if hasattr(rel, "to_arrow_table") else rel.arrow()
    finally:
        con.close()

    return pl.from_arrow(arrow_out)  # type: ignore[return-value]


def compute_ema(values: np.ndarray, period: int) -> np.ndarray:
    """Compute standard EMA (alpha = 2 / (period + 1)), SMA-seeded at index `period - 1`."""
    n = len(values)
    ema = np.full(n, np.nan, dtype=np.float64)
    if n < period or period <= 0:
        return ema
    alpha = 2.0 / (period + 1.0)
    ema[period - 1] = float(np.mean(values[:period]))
    for i in range(period, n):
        ema[i] = alpha * float(values[i]) + (1.0 - alpha) * ema[i - 1]
    return ema


def compute_wilder_atr(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    period: int = 14,
) -> np.ndarray:
    """Compute Wilder's Average True Range (RMA smoothing, alpha = 1 / period).

    True Range:
        TR_0 = H_0 - L_0
        TR_t = max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|)
    Seed:
        ATR_{period - 1} = mean(TR_0 .. TR_{period - 1})
    Recurrence:
        ATR_t = (ATR_{t-1} * (period - 1) + TR_t) / period
    """
    n = len(close)
    atr = np.full(n, np.nan, dtype=np.float64)
    if n < period or period <= 0:
        return atr

    tr = np.empty(n, dtype=np.float64)
    tr[0] = float(high[0] - low[0])
    if n > 1:
        prev_c = close[:-1]
        hl = high[1:] - low[1:]
        hc = np.abs(high[1:] - prev_c)
        lc = np.abs(low[1:] - prev_c)
        tr[1:] = np.maximum(hl, np.maximum(hc, lc))

    atr[period - 1] = float(np.mean(tr[:period]))
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / float(period)
    return atr


def compute_benchmark_atr_extension(
    bars_df: pl.DataFrame,
    symbol: str,
    *,
    ema_period: int = 50,
    atr_period: int = 14,
) -> pl.DataFrame:
    """Compute `(Close - EMA_50) / Wilder_ATR_14` for a benchmark ETF (`SPY` or `QQQ`)."""
    sym_df = (
        bars_df.filter(pl.col("symbol") == symbol)
        .unique(subset=["date"], keep="last")
        .sort("date")
    )
    prefix = symbol.lower()
    schema = {
        "date": pl.Date,
        f"{prefix}_close": pl.Float64,
        f"{prefix}_ema50": pl.Float64,
        f"{prefix}_atr14": pl.Float64,
        f"{prefix}_atr_ext": pl.Float64,
    }
    if sym_df.is_empty():
        return pl.DataFrame(schema=schema)

    highs = sym_df["high"].to_numpy().astype(np.float64)
    lows = sym_df["low"].to_numpy().astype(np.float64)
    closes = sym_df["close"].to_numpy().astype(np.float64)

    ema50 = compute_ema(closes, period=ema_period)
    atr14 = compute_wilder_atr(highs, lows, closes, period=atr_period)

    with np.errstate(divide="ignore", invalid="ignore"):
        atr_ext = np.where((atr14 > 0) & ~np.isnan(ema50), (closes - ema50) / atr14, np.nan)

    def _to_nullable(arr: np.ndarray) -> list[float | None]:
        return [None if np.isnan(v) else float(v) for v in arr]

    return pl.DataFrame(
        {
            "date": sym_df["date"].to_list(),
            f"{prefix}_close": [float(v) for v in closes],
            f"{prefix}_ema50": _to_nullable(ema50),
            f"{prefix}_atr14": _to_nullable(atr14),
            f"{prefix}_atr_ext": _to_nullable(atr_ext),
        },
        schema=schema,
    )
