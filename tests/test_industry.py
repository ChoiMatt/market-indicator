"""Unit tests for Sections 4 & 5: Industry lift, z-score, fixed-cohort Δlift, pace, and streaks."""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl

from config.settings import Settings
from src.analytics.industry import (
    attach_significance_streaks,
    classify_signal_archetype,
    compute_industry_snapshot,
)


def _build_synthetic_features(target_date: dt.date) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Build exact controlled cross-section for mathematical verification of Sections 4 & 5."""
    feat_rows: list[dict[str, object]] = []
    tick_rows: list[dict[str, object]] = []

    def _add_group(
        prefix: str,
        industry: str,
        sector: str,
        count: int,
        mlt_today_n: int,
        mlt_21d_n: int,
        ret_63d_leader: float,
        ret_63d_non: float,
        ret_21d_val: float,
        ret_5d_val: float,
        new_ipo_count: int = 0,
    ) -> None:
        for i in range(count):
            sym = f"{prefix}{i:03d}"
            is_new = i >= (count - new_ipo_count)
            r63 = ret_63d_leader if i < mlt_today_n else ret_63d_non
            r63_lag = None if is_new else (0.25 if i < mlt_21d_n else 0.02)
            feat_rows.append(
                {
                    "symbol": sym,
                    "date": target_date,
                    "open": 50.0,
                    "high": 51.0,
                    "low": 49.0,
                    "close": 50.0,
                    "volume": 500_000.0,
                    "filter_close": 50.0,
                    "filter_volume": 500_000.0,
                    "dollar_volume": 25_000_000.0,
                    "ret_1d": 0.01,
                    "sma_20": 48.0,
                    "sma_50": 46.0,
                    "ret_5d": ret_5d_val,
                    "ret_21d": ret_21d_val,
                    "ret_63d": r63,
                    "ret_63d_lag21": r63_lag,
                }
            )
            tick_rows.append(
                {
                    "symbol": sym,
                    "type": "CS",
                    "industry": industry,
                    "sector": sector,
                }
            )

    # Industry 1: Strong Broad Leader (n=40, 24 leaders today, 10 leaders 21d ago, 2 new IPOs)
    _add_group("SEM", "Semiconductors", "Technology", 40, 24, 10, 0.36, 0.06, 0.14, 0.04, new_ipo_count=2)
    # Industry 2: Narrow-Breadth Trap (n=40, 18 leaders today, 16 leaders 21d ago, majority negative -15%)
    _add_group("BIO", "Biotech & Pharma", "Health Care", 40, 18, 16, 0.40, -0.15, -0.05, -0.02)
    # Industry 3: Fading Former Leader (n=40, 4 leaders today, 22 leaders 21d ago)
    _add_group("CRP", "Crypto & Specialty Finance", "Financials", 40, 4, 22, 0.24, -0.09, -0.12, -0.05)
    # Industry 4: Weak / Early Turnaround (n=40, 2 leaders today, 2 leaders 21d ago, 21d turning positive)
    _add_group("CON", "Construction & Engineering", "Industrials", 40, 2, 2, 0.22, -0.18, 0.01, 0.03)
    # Industry 5: Neutral baseline (n=40, 10 leaders today, 10 leaders 21d ago)
    _add_group("BNK", "Regional & Commercial Banks", "Financials", 40, 10, 10, 0.24, 0.03, 0.02, 0.01)
    # Small Industry (n=10 < 20): must be excluded from ranked table
    _add_group("SML", "Coal & Consumable Fuels", "Energy", 10, 6, 5, 0.30, 0.05, 0.06, 0.02)
    # Unclassified (n=10): must be excluded from ranked table & reported in footer
    _add_group("UNC", "Unclassified", "Unclassified", 10, 2, 2, 0.25, -0.04, -0.01, 0.00)

    return pl.DataFrame(feat_rows), pl.DataFrame(tick_rows)


def test_lift_weighted_average_is_exactly_one_and_z_score_exact() -> None:
    day = dt.date(2026, 11, 20)
    feats, ticks = _build_synthetic_features(day)
    snap = compute_industry_snapshot(feats, ticks, day, settings=Settings())

    # Total U_mom = 40*5 + 10 + 10 = 220; total leaders = 24 + 18 + 4 + 2 + 10 + 6 + 2 = 66
    assert snap.market_base_n == 220
    assert snap.market_mlt_n == 66
    expected_p0 = 66.0 / 220.0  # 0.30 exactly!
    assert math.isclose(snap.market_p0, expected_p0, rel_tol=1e-12)

    # Small industry (<20) and Unclassified must be excluded from ranked table
    ranked_names = set(snap.level_table["industry"].to_list())
    assert "Coal & Consumable Fuels" not in ranked_names
    assert "Unclassified" not in ranked_names
    assert snap.small_industry_count == 1
    assert snap.small_industry_stock_count == 10
    assert snap.unclassified_count == 10
    assert math.isclose(snap.unclassified_pct, 10.0 / 220.0 * 100.0, rel_tol=1e-12)

    # Exact weighted average of lift across ALL industries (ranked + small + unclassified) == 1.00
    all_groups = feats.join(ticks, on="symbol").group_by("industry").agg(
        pl.len().alias("n"),
        (pl.col("ret_63d") >= 0.20).sum().alias("k"),
    )
    weighted_lift = sum(
        (r["n"] * ((r["k"] / r["n"]) / snap.market_p0)) for r in all_groups.to_dicts()
    ) / snap.market_base_n
    assert math.isclose(weighted_lift, 1.0, rel_tol=1e-12)

    # Exact binomial z-score check on Semiconductors (n=40, k=24, p0=0.30)
    semi = snap.level_table.filter(pl.col("industry") == "Semiconductors").to_dicts()[0]
    expected_lift = (24.0 / 40.0) / 0.30  # 2.00x
    expected_z = (24.0 - 40.0 * 0.30) / math.sqrt(40.0 * 0.30 * 0.70)
    assert math.isclose(semi["lift"], expected_lift, rel_tol=1e-12)
    assert math.isclose(semi["z_score"], expected_z, rel_tol=1e-12)
    assert semi["tier"] == "strong"
    assert semi["q_value_fdr"] < 0.05

    # Narrow-breadth trap check: Biotech has z > +1.96 (18/40 = 45% vs 30%, z = +2.07) yet median 63d = -15%
    bio = snap.level_table.filter(pl.col("industry") == "Biotech & Pharma").to_dicts()[0]
    assert bio["z_score"] > 1.96
    assert math.isclose(bio["med_63d"], -0.15, rel_tol=1e-12)
    assert bio["archetype"] == "Narrow-Breadth Trap"

    # Tier ordering check: strong (lift desc), neutral (lift desc), weak (lift asc)
    tiers = snap.level_table["tier"].to_list()
    strong_idx = [i for i, t in enumerate(tiers) if t == "strong"]
    neutral_idx = [i for i, t in enumerate(tiers) if t == "neutral"]
    weak_idx = [i for i, t in enumerate(tiers) if t == "weak"]
    assert max(strong_idx) < min(neutral_idx)
    assert max(neutral_idx) < min(weak_idx)
    weak_lifts = snap.level_table.filter(pl.col("tier") == "weak")["lift"].to_list()
    assert weak_lifts == sorted(weak_lifts)  # Weak tier sorted ascending by lift


def test_fixed_cohort_delta_lift_excludes_ipos_and_exact_pace_and_corr() -> None:
    day = dt.date(2026, 11, 20)
    feats, ticks = _build_synthetic_features(day)
    snap = compute_industry_snapshot(feats, ticks, day, settings=Settings())

    # 2 newly listed Semiconductors stocks lack ret_63d_lag21 -> must be excluded from fixed cohort
    assert snap.excluded_new_listings_count == 2
    assert snap.fixed_cohort_n == 218

    semi_dir = snap.direction_table.filter(pl.col("industry") == "Semiconductors").to_dicts()[0]
    assert semi_dir["fixed_base_n"] == 38  # 40 - 2 IPOs
    assert semi_dir["delta_lift"] > 0.5  # Strongly strengthening

    # Exact pace formula: median(R_21) - median(R_63) / 3
    con_dir = snap.direction_table.filter(pl.col("industry") == "Construction & Engineering").to_dicts()[0]
    # 2 leaders (+0.22) and 38 non-leaders (-0.18) -> median R_63 = -0.18, median R_21 = +0.01
    # pace = 0.01 - (-0.18 / 3) = +0.07
    assert math.isclose(con_dir["pace"], 0.07, rel_tol=1e-12)
    assert con_dir["archetype"] == "Early Turnaround"

    # Cross-sectional Pearson correlation r(Δlift, pace) matches numpy exactly
    xs = snap.direction_table["delta_lift"].to_numpy()
    ys = snap.direction_table["pace"].to_numpy()
    expected_r = float(np.corrcoef(xs, ys)[0, 1])
    assert snap.correlation_r is not None
    assert math.isclose(snap.correlation_r, expected_r, rel_tol=1e-12)


def test_edge_case_zero_and_all_momentum_leaders() -> None:
    day = dt.date(2026, 11, 20)
    for r63_val in (-0.10, 0.35):
        feats = pl.DataFrame(
            {
                "symbol": [f"S{i}" for i in range(25)],
                "date": [day] * 25,
                "open": [20.0] * 25,
                "high": [21.0] * 25,
                "low": [19.0] * 25,
                "close": [20.0] * 25,
                "volume": [500_000.0] * 25,
                "filter_close": [20.0] * 25,
                "filter_volume": [500_000.0] * 25,
                "dollar_volume": [10_000_000.0] * 25,
                "ret_1d": [0.01] * 25,
                "sma_20": [19.0] * 25,
                "sma_50": [18.0] * 25,
                "ret_5d": [0.01] * 25,
                "ret_21d": [0.02] * 25,
                "ret_63d": [r63_val] * 25,
                "ret_63d_lag21": [r63_val] * 25,
            }
        )
        ticks = pl.DataFrame(
            {
                "symbol": [f"S{i}" for i in range(25)],
                "type": ["CS"] * 25,
                "industry": ["Software & Cloud"] * 25,
                "sector": ["Technology"] * 25,
            }
        )
        snap = compute_industry_snapshot(feats, ticks, day, settings=Settings())
        row = snap.level_table.to_dicts()[0]
        assert row["z_score"] == 0.0
        assert not math.isnan(row["lift"])


def test_significance_streaks_and_archetypes() -> None:
    df = pl.DataFrame(
        {
            "date": [
                dt.date(2026, 11, 16),
                dt.date(2026, 11, 17),
                dt.date(2026, 11, 18),
                dt.date(2026, 11, 19),
                dt.date(2026, 11, 20),
            ],
            "industry": ["Semiconductors"] * 5,
            "tier": ["strong", "strong", "neutral", "weak", "weak"],
        }
    )
    out = attach_significance_streaks(df)
    assert out["streak_days"].to_list() == [1, 2, 0, -1, -2]

    assert (
        classify_signal_archetype(lift=1.8, z_score=2.5, med_63d=0.12, delta_lift=0.4, pace=0.04)
        == "True Broad Leader"
    )
    assert (
        classify_signal_archetype(lift=1.6, z_score=2.2, med_63d=-0.10, delta_lift=0.1, pace=-0.02)
        == "Narrow-Breadth Trap"
    )
    assert (
        classify_signal_archetype(lift=1.5, z_score=1.1, med_63d=-0.02, med_21d=-0.03, delta_lift=0.8, pace=-0.03)
        == "Defensive Illusion"
    )
    assert (
        classify_signal_archetype(lift=2.5, z_score=5.0, med_63d=0.20, med_21d=0.03, delta_lift=0.7, pace=-0.036)
        == "Broad Leader"
    )
    assert (
        classify_signal_archetype(lift=0.7, z_score=-1.2, med_63d=0.05, delta_lift=-0.9, pace=-0.08)
        == "Fading Leader"
    )
    assert (
        classify_signal_archetype(lift=0.1, z_score=-2.4, med_63d=-0.18, delta_lift=0.0, pace=0.03)
        == "Early Turnaround"
    )
