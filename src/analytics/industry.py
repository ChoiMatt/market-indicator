"""Industry Momentum Level Table & Direction Rotation Analytics (Sections 4 & 5)."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from config.settings import Settings
from src.analytics.features import compute_stock_features
from src.ingest.alpaca_client import BENCHMARK_ETFS
from src.ingest.sic_mapper import UNCLASSIFIED_INDUSTRY

Z_THRESHOLD = 1.96


@dataclass(frozen=True, slots=True)
class IndustrySnapshot:
    """Complete Section 4 & Section 5 analytical snapshot for a single trading day."""

    date: dt.date
    market_base_n: int
    market_mlt_n: int
    market_p0: float
    level_table: pl.DataFrame
    direction_table: pl.DataFrame
    correlation_r: float | None
    unclassified_count: int
    unclassified_pct: float
    unclassified_med_63d: float | None
    small_industry_count: int
    small_industry_stock_count: int
    excluded_new_listings_count: int
    fixed_cohort_n: int
    fixed_p0_today: float
    fixed_p0_21d_ago: float


def _two_sided_normal_p(z_val: float) -> float:
    return float(math.erfc(abs(z_val) / math.sqrt(2.0)))


def _benjamini_hochberg_fdr(p_values: list[float]) -> list[float]:
    """Compute Benjamini-Hochberg FDR-adjusted q-values in original index order."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    q_values = [1.0] * m
    running_min = 1.0
    for rank in range(m, 0, -1):
        orig_idx, p_val = indexed[rank - 1]
        raw_q = (p_val * m) / float(rank)
        running_min = min(running_min, raw_q)
        q_values[orig_idx] = min(1.0, running_min)
    return q_values


def classify_signal_archetype(
    *,
    lift: float,
    z_score: float,
    med_63d: float | None,
    delta_lift: float | None,
    pace: float | None,
    med_21d: float | None = None,
) -> str:
    """Classify an industry into Section 5.3's actionable rotation playbook."""
    m63 = med_63d if med_63d is not None else 0.0
    m21 = med_21d if med_21d is not None else (pace + m63 / 3.0 if pace is not None else 0.0)
    dl = delta_lift if delta_lift is not None else 0.0
    pc = pace if pace is not None else 0.0

    if z_score > Z_THRESHOLD and m63 < 0.0:
        return "Narrow-Breadth Trap"
    if z_score > Z_THRESHOLD and m63 >= 0.0 and dl >= 0.0 and pc >= 0.0:
        return "True Broad Leader"
    # Defensive / "Falling-Less" Illusion: rising relative share (Δlift) while absolute
    # returns are flat or negative (med_63d <= +5% and 21d median <= 0%)
    if dl >= 0.35 and pc <= -0.015 and m63 <= 0.05 and m21 <= 0.0:
        return "Defensive Illusion"
    if dl <= -0.35 and pc <= -0.025:
        return "Fading Leader"
    if lift <= 0.65 and m63 <= -0.05 and pc >= 0.015:
        return "Early Turnaround"
    if z_score > Z_THRESHOLD:
        return "Broad Leader"
    if z_score < -Z_THRESHOLD:
        return "Lagging Industry"
    return "Neutral"


def compute_industry_snapshot(
    features_df: pl.DataFrame,
    tickers_df: pl.DataFrame,
    target_date: dt.date,
    *,
    settings: Settings | None = None,
) -> IndustrySnapshot:
    """Compute Section 4 (Level) and Section 5 (Fixed-Cohort Δlift & pace) on `target_date`."""
    cfg = settings or Settings()

    meta_cols = ["symbol", "type", "industry"]
    if "sector" in tickers_df.columns:
        meta_cols.append("sector")
    meta = (
        tickers_df.select(meta_cols)
        .filter(pl.col("type").is_in(["CS", "ADRC"]) & ~pl.col("symbol").is_in(list(BENCHMARK_ETFS)))
        .unique(subset=["symbol"], keep="last")
    )
    if "sector" not in meta.columns:
        meta = meta.with_columns(pl.lit("Unknown").alias("sector"))

    day_df = (
        features_df.filter(pl.col("date") == target_date)
        .join(meta, on="symbol", how="inner")
        .filter(
            (pl.col("filter_close") >= cfg.min_price)
            & (pl.col("dollar_volume") >= cfg.min_momentum_dollar_volume)
            & pl.col("ret_63d").is_not_null()
        )
        .with_columns(
            pl.col("industry").fill_null(UNCLASSIFIED_INDUSTRY),
            (pl.col("ret_63d") >= cfg.momentum_return_threshold).alias("is_mlt_today"),
            pl.when(pl.col("ret_63d_lag21").is_not_null())
            .then(pl.col("ret_63d_lag21") >= cfg.momentum_return_threshold)
            .otherwise(None)
            .alias("is_mlt_21d_ago"),
        )
    )

    market_base_n = day_df.height
    market_mlt_n = int(day_df["is_mlt_today"].sum()) if market_base_n > 0 else 0
    market_p0 = (market_mlt_n / market_base_n) if market_base_n > 0 else 0.0

    # --- Unclassified statistics for table footer ---
    unc_df = day_df.filter(pl.col("industry") == UNCLASSIFIED_INDUSTRY)
    unclassified_count = unc_df.height
    unclassified_pct = (unclassified_count / market_base_n * 100.0) if market_base_n > 0 else 0.0
    unclassified_med_63d = (
        float(unc_df["ret_63d"].median())  # type: ignore[arg-type]
        if unclassified_count > 0
        else None
    )

    # --- Section 4: Industry Level Table ---
    classified_df = day_df.filter(pl.col("industry") != UNCLASSIFIED_INDUSTRY)
    grouped_level = (
        classified_df.group_by("industry")
        .agg(
            pl.col("sector").first().alias("sector"),
            pl.len().cast(pl.Int64).alias("base_n"),
            pl.col("is_mlt_today").sum().cast(pl.Int64).alias("mlt_n"),
            pl.col("ret_63d").median().cast(pl.Float64).alias("med_63d"),
            pl.col("ret_21d").median().cast(pl.Float64).alias("med_21d"),
            pl.col("ret_5d").median().cast(pl.Float64).alias("med_5d"),
        )
        if classified_df.height > 0
        else pl.DataFrame(
            schema={
                "industry": pl.Utf8,
                "sector": pl.Utf8,
                "base_n": pl.Int64,
                "mlt_n": pl.Int64,
                "med_63d": pl.Float64,
                "med_21d": pl.Float64,
                "med_5d": pl.Float64,
            }
        )
    )

    small_df = grouped_level.filter(pl.col("base_n") < cfg.min_industry_base)
    small_industry_count = small_df.height
    small_industry_stock_count = int(small_df["base_n"].sum()) if small_industry_count > 0 else 0

    eligible_level = grouped_level.filter(pl.col("base_n") >= cfg.min_industry_base)
    level_rows: list[dict[str, Any]] = []
    for rec in eligible_level.to_dicts():
        n_i = int(rec["base_n"])
        k_i = int(rec["mlt_n"])
        p_i = k_i / float(n_i) if n_i > 0 else 0.0
        lift_i = (p_i / market_p0) if market_p0 > 0.0 else 0.0
        if 0.0 < market_p0 < 1.0 and n_i > 0:
            denom = math.sqrt(n_i * market_p0 * (1.0 - market_p0))
            z_i = (k_i - n_i * market_p0) / denom if denom > 0 else 0.0
        else:
            z_i = 0.0

        p_val = _two_sided_normal_p(z_i)
        if z_i > Z_THRESHOLD:
            tier = "strong"
        elif z_i < -Z_THRESHOLD:
            tier = "weak"
        else:
            tier = "neutral"

        med63 = rec["med_63d"]
        med21 = rec["med_21d"]
        med5 = rec["med_5d"]
        pace_val = (
            float(med21) - (float(med63) / 3.0)
            if med21 is not None and med63 is not None
            else None
        )

        level_rows.append(
            {
                "date": target_date,
                "industry": rec["industry"],
                "sector": rec["sector"],
                "base_n": n_i,
                "mlt_n": k_i,
                "penetration_pct": p_i * 100.0,
                "lift": lift_i,
                "z_score": z_i,
                "p_value": p_val,
                "tier": tier,
                "med_63d": float(med63) if med63 is not None else None,
                "med_21d": float(med21) if med21 is not None else None,
                "med_5d": float(med5) if med5 is not None else None,
                "pace_level": pace_val,
            }
        )

    # Apply Benjamini-Hochberg FDR across all eligible industries
    q_vals = _benjamini_hochberg_fdr([r["p_value"] for r in level_rows])
    for row, qv in zip(level_rows, q_vals, strict=True):
        row["q_value_fdr"] = qv

    # --- Section 5: Fixed-Cohort Δlift & pace ---
    fixed_df = day_df.filter(pl.col("ret_63d_lag21").is_not_null())
    fixed_cohort_n = fixed_df.height
    excluded_new_listings_count = market_base_n - fixed_cohort_n

    fixed_mlt_today = int(fixed_df["is_mlt_today"].sum()) if fixed_cohort_n > 0 else 0
    fixed_mlt_21d = int(fixed_df["is_mlt_21d_ago"].sum()) if fixed_cohort_n > 0 else 0
    fixed_p0_today = (fixed_mlt_today / fixed_cohort_n) if fixed_cohort_n > 0 else 0.0
    fixed_p0_21d = (fixed_mlt_21d / fixed_cohort_n) if fixed_cohort_n > 0 else 0.0

    fixed_classified = fixed_df.filter(pl.col("industry") != UNCLASSIFIED_INDUSTRY)
    grouped_dir = (
        fixed_classified.group_by("industry")
        .agg(
            pl.col("sector").first().alias("sector"),
            pl.len().cast(pl.Int64).alias("fixed_base_n"),
            pl.col("is_mlt_today").sum().cast(pl.Int64).alias("fixed_mlt_today"),
            pl.col("is_mlt_21d_ago").sum().cast(pl.Int64).alias("fixed_mlt_21d"),
            pl.col("ret_63d").median().cast(pl.Float64).alias("med_63d"),
            pl.col("ret_21d").median().cast(pl.Float64).alias("med_21d"),
            pl.col("ret_5d").median().cast(pl.Float64).alias("med_5d"),
        )
        .filter(pl.col("fixed_base_n") >= cfg.min_industry_base)
        if fixed_classified.height > 0
        else pl.DataFrame(
            schema={
                "industry": pl.Utf8,
                "sector": pl.Utf8,
                "fixed_base_n": pl.Int64,
                "fixed_mlt_today": pl.Int64,
                "fixed_mlt_21d": pl.Int64,
                "med_63d": pl.Float64,
                "med_21d": pl.Float64,
                "med_5d": pl.Float64,
            }
        )
    )

    dir_by_ind: dict[str, dict[str, Any]] = {}
    dir_rows: list[dict[str, Any]] = []
    for rec in grouped_dir.to_dicts():
        n_f = int(rec["fixed_base_n"])
        p_t = float(rec["fixed_mlt_today"]) / float(n_f) if n_f > 0 else 0.0
        p_prev = float(rec["fixed_mlt_21d"]) / float(n_f) if n_f > 0 else 0.0
        lift_t = (p_t / fixed_p0_today) if fixed_p0_today > 0.0 else 0.0
        lift_prev = (p_prev / fixed_p0_21d) if fixed_p0_21d > 0.0 else 0.0
        delta_lift = lift_t - lift_prev

        med63 = float(rec["med_63d"]) if rec["med_63d"] is not None else None
        med21 = float(rec["med_21d"]) if rec["med_21d"] is not None else None
        med5 = float(rec["med_5d"]) if rec["med_5d"] is not None else None
        pace = (med21 - med63 / 3.0) if (med21 is not None and med63 is not None) else None

        drow = {
            "date": target_date,
            "industry": rec["industry"],
            "sector": rec["sector"],
            "fixed_base_n": n_f,
            "lift_today_fixed": lift_t,
            "lift_21d_ago_fixed": lift_prev,
            "delta_lift": delta_lift,
            "med_63d": med63,
            "med_21d": med21,
            "med_5d": med5,
            "pace": pace,
        }
        dir_rows.append(drow)
        dir_by_ind[rec["industry"]] = drow

    # Enrich level rows with fixed-cohort Δlift, pace, and Signal Archetype
    for row in level_rows:
        dinfo = dir_by_ind.get(row["industry"])
        row["fixed_base_n"] = dinfo["fixed_base_n"] if dinfo else None
        row["lift_today_fixed"] = dinfo["lift_today_fixed"] if dinfo else None
        row["lift_21d_ago_fixed"] = dinfo["lift_21d_ago_fixed"] if dinfo else None
        row["delta_lift"] = dinfo["delta_lift"] if dinfo else None
        row["pace"] = dinfo["pace"] if dinfo else row["pace_level"]
        row["archetype"] = classify_signal_archetype(
            lift=row["lift"],
            z_score=row["z_score"],
            med_63d=row["med_63d"],
            med_21d=row["med_21d"],
            delta_lift=row["delta_lift"],
            pace=row["pace"],
        )
        row.pop("pace_level", None)

    # Also attach z_score & archetype onto direction_rows
    level_by_ind = {r["industry"]: r for r in level_rows}
    for drow in dir_rows:
        linfo = level_by_ind.get(drow["industry"])
        drow["z_score"] = linfo["z_score"] if linfo else 0.0
        drow["tier"] = linfo["tier"] if linfo else "neutral"
        drow["archetype"] = (
            linfo["archetype"]
            if linfo
            else classify_signal_archetype(
                lift=drow["lift_today_fixed"],
                z_score=0.0,
                med_63d=drow["med_63d"],
                med_21d=drow["med_21d"],
                delta_lift=drow["delta_lift"],
                pace=drow["pace"],
            )
        )

    # Order Level Table strictly by Tier 1 (lift desc), Tier 2 (lift desc), Tier 3 (lift asc)
    tier_strong = sorted(
        [r for r in level_rows if r["tier"] == "strong"],
        key=lambda r: (-r["lift"], -r["z_score"]),
    )
    tier_neutral = sorted(
        [r for r in level_rows if r["tier"] == "neutral"],
        key=lambda r: (-r["lift"], -r["z_score"]),
    )
    tier_weak = sorted(
        [r for r in level_rows if r["tier"] == "weak"],
        key=lambda r: (r["lift"], r["z_score"]),
    )
    ordered_level = tier_strong + tier_neutral + tier_weak

    level_schema = {
        "date": pl.Date,
        "industry": pl.Utf8,
        "sector": pl.Utf8,
        "base_n": pl.Int64,
        "mlt_n": pl.Int64,
        "penetration_pct": pl.Float64,
        "lift": pl.Float64,
        "z_score": pl.Float64,
        "p_value": pl.Float64,
        "q_value_fdr": pl.Float64,
        "tier": pl.Utf8,
        "med_63d": pl.Float64,
        "med_21d": pl.Float64,
        "med_5d": pl.Float64,
        "fixed_base_n": pl.Int64,
        "lift_today_fixed": pl.Float64,
        "lift_21d_ago_fixed": pl.Float64,
        "delta_lift": pl.Float64,
        "pace": pl.Float64,
        "archetype": pl.Utf8,
    }
    dir_schema = {
        "date": pl.Date,
        "industry": pl.Utf8,
        "sector": pl.Utf8,
        "fixed_base_n": pl.Int64,
        "lift_today_fixed": pl.Float64,
        "lift_21d_ago_fixed": pl.Float64,
        "delta_lift": pl.Float64,
        "med_63d": pl.Float64,
        "med_21d": pl.Float64,
        "med_5d": pl.Float64,
        "pace": pl.Float64,
        "z_score": pl.Float64,
        "tier": pl.Utf8,
        "archetype": pl.Utf8,
    }

    level_table = pl.DataFrame(ordered_level, schema=level_schema) if ordered_level else pl.DataFrame(schema=level_schema)
    dir_rows_sorted = sorted(dir_rows, key=lambda r: -(r["delta_lift"] if r["delta_lift"] is not None else 0.0))
    direction_table = pl.DataFrame(dir_rows_sorted, schema=dir_schema) if dir_rows_sorted else pl.DataFrame(schema=dir_schema)

    # Cross-sectional Pearson correlation r(Δlift, pace) across eligible industries
    valid_pairs = [
        (r["delta_lift"], r["pace"])
        for r in dir_rows_sorted
        if r["delta_lift"] is not None and r["pace"] is not None
    ]
    corr_r: float | None = None
    if len(valid_pairs) >= 3:
        xs = np.array([p[0] for p in valid_pairs], dtype=np.float64)
        ys = np.array([p[1] for p in valid_pairs], dtype=np.float64)
        if float(np.std(xs)) > 0.0 and float(np.std(ys)) > 0.0:
            corr_val = float(np.corrcoef(xs, ys)[0, 1])
            if not math.isnan(corr_val):
                corr_r = corr_val

    return IndustrySnapshot(
        date=target_date,
        market_base_n=market_base_n,
        market_mlt_n=market_mlt_n,
        market_p0=market_p0,
        level_table=level_table,
        direction_table=direction_table,
        correlation_r=corr_r,
        unclassified_count=unclassified_count,
        unclassified_pct=unclassified_pct,
        unclassified_med_63d=unclassified_med_63d,
        small_industry_count=small_industry_count,
        small_industry_stock_count=small_industry_stock_count,
        excluded_new_listings_count=excluded_new_listings_count,
        fixed_cohort_n=fixed_cohort_n,
        fixed_p0_today=fixed_p0_today,
        fixed_p0_21d_ago=fixed_p0_21d,
    )


def _attach_streaks_to_snapshot(
    snapshot: IndustrySnapshot,
    history_df: pl.DataFrame,
) -> IndustrySnapshot:
    """Return a copy of `snapshot` with `streak_days` joined from `history_df`."""
    if snapshot.level_table.is_empty() or history_df.is_empty():
        return snapshot
    day_streaks = history_df.filter(pl.col("date") == snapshot.date).select(
        ["industry", "streak_days"]
    )
    enriched_level = snapshot.level_table.join(
        day_streaks, on="industry", how="left"
    ).with_columns(pl.col("streak_days").fill_null(0).cast(pl.Int64))
    return IndustrySnapshot(
        date=snapshot.date,
        market_base_n=snapshot.market_base_n,
        market_mlt_n=snapshot.market_mlt_n,
        market_p0=snapshot.market_p0,
        level_table=enriched_level,
        direction_table=snapshot.direction_table,
        correlation_r=snapshot.correlation_r,
        unclassified_count=snapshot.unclassified_count,
        unclassified_pct=snapshot.unclassified_pct,
        unclassified_med_63d=snapshot.unclassified_med_63d,
        small_industry_count=snapshot.small_industry_count,
        small_industry_stock_count=snapshot.small_industry_stock_count,
        excluded_new_listings_count=snapshot.excluded_new_listings_count,
        fixed_cohort_n=snapshot.fixed_cohort_n,
        fixed_p0_today=snapshot.fixed_p0_today,
        fixed_p0_21d_ago=snapshot.fixed_p0_21d_ago,
    )


def compute_industry_snapshots(
    bars_df: pl.DataFrame,
    tickers_df: pl.DataFrame,
    dates: list[dt.date],
    *,
    settings: Settings | None = None,
    features_df: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, dict[dt.date, IndustrySnapshot]]:
    """Compute streak-enriched `IndustrySnapshot` objects for every date in `dates`."""
    feats = features_df if features_df is not None else compute_stock_features(bars_df)
    sorted_dates = sorted(set(dates))
    frames: list[pl.DataFrame] = []
    raw_snaps: dict[dt.date, IndustrySnapshot] = {}

    for day in sorted_dates:
        snap = compute_industry_snapshot(feats, tickers_df, day, settings=settings)
        if not snap.level_table.is_empty():
            frames.append(snap.level_table)
        raw_snaps[day] = snap

    if not frames:
        return pl.DataFrame(), raw_snaps

    history_df = pl.concat(frames, how="vertical").sort(["industry", "date"])
    history_df = attach_significance_streaks(history_df)
    enriched_snaps = {
        day: _attach_streaks_to_snapshot(snap, history_df)
        for day, snap in raw_snaps.items()
    }
    return history_df, enriched_snaps


def compute_industry_history(
    bars_df: pl.DataFrame,
    tickers_df: pl.DataFrame,
    dates: list[dt.date],
    *,
    settings: Settings | None = None,
    features_df: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, IndustrySnapshot | None]:
    """Compute industry tables across `dates` and attach consecutive significance streaks."""
    history_df, snaps = compute_industry_snapshots(
        bars_df,
        tickers_df,
        dates,
        settings=settings,
        features_df=features_df,
    )
    if not snaps:
        return history_df, None
    latest_date = max(snaps.keys())
    return history_df, snaps[latest_date]


def attach_significance_streaks(industry_history_df: pl.DataFrame) -> pl.DataFrame:
    """Add `streak_days`: positive consecutive days in `strong` tier, negative in `weak` tier."""
    if industry_history_df.is_empty():
        return industry_history_df.with_columns(pl.lit(0, dtype=pl.Int64).alias("streak_days"))

    ordered = industry_history_df.sort(["industry", "date"])
    rows = ordered.to_dicts()
    streaks: list[int] = []
    prev_ind: str | None = None
    cur_streak = 0

    for row in rows:
        ind = str(row["industry"])
        tier = str(row["tier"])
        if ind != prev_ind:
            cur_streak = 0
            prev_ind = ind

        if tier == "strong":
            cur_streak = cur_streak + 1 if cur_streak > 0 else 1
        elif tier == "weak":
            cur_streak = cur_streak - 1 if cur_streak < 0 else -1
        else:
            cur_streak = 0
        streaks.append(cur_streak)

    return ordered.with_columns(pl.Series("streak_days", streaks, dtype=pl.Int64))
