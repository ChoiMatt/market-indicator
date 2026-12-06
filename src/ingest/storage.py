"""Partitioned Parquet storage and DuckDB query helpers."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Sequence
from pathlib import Path

import duckdb
import polars as pl

from src.ingest.alpaca_client import BARS_SCHEMA
from src.ingest.sp500_client import SP500_SCHEMA

logger = logging.getLogger(__name__)


def atomic_write_parquet(df: pl.DataFrame, target_path: Path) -> None:
    """Atomically replace a Parquet file via temporary write + rename."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".parquet.tmp")
    df.write_parquet(tmp_path, compression="zstd")
    tmp_path.replace(target_path)


def upsert_bars_partitioned(
    new_bars: pl.DataFrame,
    bars_dir: Path,
    *,
    replace_symbols: Sequence[str] | None = None,
) -> int:
    """Upsert OHLCV bars into `bars_dir/year=YYYY/bars.parquet` partitions.

    When `replace_symbols` is supplied, existing rows for those symbols inside
    touched years are replaced cleanly (used for full-history split corrections).
    Returns total rows written across touched partitions.
    """
    if new_bars.is_empty():
        return 0

    bars_dir.mkdir(parents=True, exist_ok=True)
    normalized = new_bars.select(list(BARS_SCHEMA.keys())).with_columns(
        pl.col("date").dt.year().alias("_year")
    )
    replace_set = set(replace_symbols or ())
    total_written = 0

    for (year_val,), part_df in normalized.group_by(["_year"], maintain_order=True):
        year_int = int(year_val)  # type: ignore[arg-type]
        part_clean = part_df.drop("_year")
        part_path = bars_dir / f"year={year_int}" / "bars.parquet"

        if part_path.exists():
            existing = pl.read_parquet(part_path)
            # Backfill raw_close/raw_volume columns if upgrading older files
            if "raw_close" not in existing.columns:
                existing = existing.with_columns(
                    pl.col("close").alias("raw_close"),
                    pl.col("volume").alias("raw_volume"),
                )
            existing = existing.select(list(BARS_SCHEMA.keys()))
            if replace_set:
                existing = existing.filter(~pl.col("symbol").is_in(list(replace_set)))
            combined = (
                pl.concat([existing, part_clean], how="vertical")
                .unique(subset=["symbol", "date"], keep="last")
                .sort(["symbol", "date"])
            )
        else:
            combined = part_clean.unique(subset=["symbol", "date"], keep="last").sort(
                ["symbol", "date"]
            )

        atomic_write_parquet(combined, part_path)
        total_written += combined.height
        logger.debug("Wrote %d bars to %s.", combined.height, part_path)

    return total_written


def query_bars_duckdb(
    bars_dir: Path,
    *,
    start_date: dt.date | None = None,
    end_date: dt.date | None = None,
    symbols: Sequence[str] | None = None,
) -> pl.DataFrame:
    """Read filtered daily bars across Hive-partitioned Parquet files using DuckDB."""
    parquet_files = sorted(bars_dir.glob("year=*/bars.parquet"))
    if not parquet_files:
        return pl.DataFrame(schema=BARS_SCHEMA)

    glob_pattern = (bars_dir / "year=*" / "bars.parquet").as_posix()
    clauses: list[str] = []
    params: list[object] = []

    if start_date is not None:
        clauses.append("date >= ?")
        params.append(start_date)
    if end_date is not None:
        clauses.append("date <= ?")
        params.append(end_date)
    if symbols:
        placeholders = ", ".join(["?"] * len(symbols))
        clauses.append(f"symbol IN ({placeholders})")
        params.extend(list(symbols))

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT
            symbol,
            CAST(date AS DATE) AS date,
            CAST(open AS DOUBLE) AS open,
            CAST(high AS DOUBLE) AS high,
            CAST(low AS DOUBLE) AS low,
            CAST(close AS DOUBLE) AS close,
            CAST(volume AS DOUBLE) AS volume,
            CAST(vwap AS DOUBLE) AS vwap,
            CAST(trade_count AS BIGINT) AS trade_count,
            CAST(COALESCE(raw_close, close) AS DOUBLE) AS raw_close,
            CAST(COALESCE(raw_volume, volume) AS DOUBLE) AS raw_volume
        FROM read_parquet('{glob_pattern}', hive_partitioning = true)
        {where_sql}
        ORDER BY symbol, date
    """

    con = duckdb.connect(database=":memory:")
    try:
        rel = con.sql(sql, params=params) if params else con.sql(sql)
        arrow_tbl = (
            rel.to_arrow_table()
            if hasattr(rel, "to_arrow_table")
            else rel.arrow()
        )
    finally:
        con.close()

    if arrow_tbl.num_rows == 0:
        return pl.DataFrame(schema=BARS_SCHEMA)
    return pl.from_arrow(arrow_tbl)  # type: ignore[return-value]


def upsert_sp500(new_sp500: pl.DataFrame, sp500_path: Path) -> pl.DataFrame:
    """Upsert FRED S&P 500 observations cleanly."""
    if new_sp500.is_empty():
        if sp500_path.exists():
            return pl.read_parquet(sp500_path)
        return pl.DataFrame(schema=SP500_SCHEMA)

    if sp500_path.exists():
        existing = pl.read_parquet(sp500_path).select(list(SP500_SCHEMA.keys()))
        combined = (
            pl.concat([existing, new_sp500.select(list(SP500_SCHEMA.keys()))], how="vertical")
            .unique(subset=["date"], keep="last")
            .sort("date")
        )
    else:
        combined = (
            new_sp500.select(list(SP500_SCHEMA.keys()))
            .unique(subset=["date"], keep="last")
            .sort("date")
        )
    atomic_write_parquet(combined, sp500_path)
    return combined


def upsert_daily_output(
    new_df: pl.DataFrame,
    output_path: Path,
    *,
    key_cols: Sequence[str],
    sort_cols: Sequence[str],
) -> pl.DataFrame:
    """Merge incremental daily analytics outputs without duplicating dates."""
    if new_df.is_empty():
        return pl.read_parquet(output_path) if output_path.exists() else new_df

    if output_path.exists():
        existing = pl.read_parquet(output_path)
        combined = (
            pl.concat([existing, new_df], how="diagonal_relaxed")
            .unique(subset=list(key_cols), keep="last")
            .sort(list(sort_cols))
        )
    else:
        combined = new_df.unique(subset=list(key_cols), keep="last").sort(list(sort_cols))
    atomic_write_parquet(combined, output_path)
    return combined
