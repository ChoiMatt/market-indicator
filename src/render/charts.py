"""Interactive Plotly charts for Sections 2, 3, and 5 of the HTML dashboard."""

from __future__ import annotations

import plotly.graph_objects as go
import polars as pl

from src.analytics.breadth import MliPercentileBands
from src.analytics.industry import IndustrySnapshot

# Empty template omits ~12 KB of unused Plotly defaults per chart and prevents
# hardcoded dark-navy template colors from fighting dark mode CSS.
_MINIMAL_TEMPLATE = go.layout.Template(data={}, layout={})

_BASE_LAYOUT = dict(
    template=_MINIMAL_TEMPLATE,
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(
        family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        size=12,
        color="#334155",
    ),
    margin=dict(l=48, r=24, t=42, b=36),
    hovermode="x unified",
)


def build_pulse_chart_html(
    daily_breadth_df: pl.DataFrame,
    *,
    lookback_days: int = 65,
) -> str:
    """Section 2: 4% Momentum Pulse diverging bar chart with ±300 reference lines."""
    sub = daily_breadth_df.sort("date").tail(lookback_days)
    if sub.is_empty():
        return "<p class='muted'>No 4% Momentum Pulse data available.</p>"

    dates = [d.isoformat() for d in sub["date"].to_list()]
    up_vals = [int(v or 0) for v in sub["up_4pct"].to_list()]
    dn_vals = [int(v or 0) for v in sub["dn_4pct"].to_list()]
    dn_neg = [-v for v in dn_vals]
    ratios = [
        f"{r:.2f}" if r is not None else "—"
        for r in sub["ratio_10d"].to_list()
    ]

    up_colors = ["#15803d" if v >= 300 else "#4ade80" for v in up_vals]
    dn_colors = ["#991b1b" if v >= 300 else "#f87171" for v in dn_vals]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=dates,
            y=up_vals,
            name="UP 4%",
            marker_color=up_colors,
            customdata=ratios,
            hovertemplate="UP 4%: %{y}<br>10d Ratio: %{customdata}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=dates,
            y=dn_neg,
            name="DN 4%",
            marker_color=dn_colors,
            customdata=dn_vals,
            hovertemplate="DN 4%: %{customdata}<extra></extra>",
        )
    )

    max_abs = max(max(up_vals, default=350), max(dn_vals, default=350), 350)
    y_bound = int(max_abs * 1.15)

    fig.add_hline(
        y=300,
        line_dash="dash",
        line_color="#15803d",
        line_width=1.3,
        annotation_text="+300 Thrust",
        annotation_position="top left",
    )
    fig.add_hline(
        y=-300,
        line_dash="dash",
        line_color="#991b1b",
        line_width=1.3,
        annotation_text="-300 Distribution",
        annotation_position="bottom left",
    )
    fig.add_hline(y=0, line_color="#64748b", line_width=1.0)

    layout = {
        **_BASE_LAYOUT,
        "barmode": "relative",
        "height": 340,
        "yaxis": dict(
            title="Stocks Moving >= 4%",
            range=[-y_bound, y_bound],
            gridcolor="rgba(148,163,184,0.22)",
            zeroline=False,
        ),
        "xaxis": dict(gridcolor="rgba(148,163,184,0.12)", type="category", nticks=10),
        "legend": dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    }
    fig.update_layout(**layout)
    return fig.to_html(
        include_plotlyjs=False,
        full_html=False,
        config={"displayModeBar": False, "responsive": True},
    )


def build_mli_chart_html(
    daily_breadth_df: pl.DataFrame,
    bands: MliPercentileBands,
    *,
    lookback_days: int = 126,
) -> str:
    """Section 3: 6-Month Momentum Leader % line chart with historical percentile bands."""
    sub = (
        daily_breadth_df.filter(pl.col("mli_pct").is_not_null())
        .sort("date")
        .tail(lookback_days)
    )
    if sub.is_empty():
        return "<p class='muted'>Insufficient history (&gt; 63 trading days required) for Momentum Leader %.</p>"

    dates = [d.isoformat() for d in sub["date"].to_list()]
    mli = [float(v) for v in sub["mli_pct"].to_list()]
    mlt_n = [int(v or 0) for v in sub["mlt_n"].to_list()]
    univ_n = [int(v or 0) for v in sub["mom_universe_n"].to_list()]
    custom = list(zip(mlt_n, univ_n, strict=True))

    y_max = max(max(mli, default=40.0), bands.p95) * 1.15

    fig = go.Figure()

    # Shaded historical regime bands
    fig.add_hrect(y0=0, y1=bands.p05, fillcolor="rgba(220,38,38,0.16)", line_width=0)
    fig.add_hrect(y0=bands.p05, y1=bands.p10, fillcolor="rgba(249,115,22,0.12)", line_width=0)
    fig.add_hrect(y0=bands.p50, y1=bands.p90, fillcolor="rgba(34,197,94,0.08)", line_width=0)
    fig.add_hrect(y0=bands.p90, y1=bands.p95, fillcolor="rgba(234,179,8,0.14)", line_width=0)
    fig.add_hrect(y0=bands.p95, y1=y_max, fillcolor="rgba(239,68,68,0.12)", line_width=0)

    for level, label, color in (
        (bands.p05, f"P5 ({bands.p05:.1f}%)", "#dc2626"),
        (bands.p10, f"P10 ({bands.p10:.1f}%)", "#ea580c"),
        (bands.p50, f"Median ({bands.p50:.1f}%)", "#64748b"),
        (bands.p90, f"P90 ({bands.p90:.1f}%)", "#ca8a04"),
        (bands.p95, f"P95 ({bands.p95:.1f}%)", "#b91c1c"),
    ):
        fig.add_hline(
            y=level,
            line_dash="dot" if level != bands.p50 else "dash",
            line_color=color,
            line_width=1.1,
            annotation_text=label,
            annotation_position="right",
            annotation_font_size=10,
        )

    fig.add_trace(
        go.Scatter(
            x=dates,
            y=mli,
            mode="lines+markers",
            name="Momentum Leader %",
            line=dict(color="#2563eb", width=2.4),
            marker=dict(size=3.5, color="#1d4ed8"),
            customdata=custom,
            hovertemplate="MLI: %{y:.2f}%<br>Leaders: %{customdata[0]} / %{customdata[1]}<extra></extra>",
        )
    )

    layout = {
        **_BASE_LAYOUT,
        "margin": dict(l=48, r=86, t=30, b=36),
        "height": 340,
        "yaxis": dict(
            title="Momentum Leaders (%)",
            range=[0, y_max],
            ticksuffix="%",
            gridcolor="rgba(148,163,184,0.20)",
        ),
        "xaxis": dict(gridcolor="rgba(148,163,184,0.12)", nticks=10),
        "showlegend": False,
    }
    fig.update_layout(**layout)
    return fig.to_html(
        include_plotlyjs=False,
        full_html=False,
        config={"displayModeBar": False, "responsive": True},
    )


def build_rotation_scatter_html(snapshot: IndustrySnapshot) -> str:
    """Section 5: Interactive Industry Rotation Quadrant Chart (`pace` vs `Δlift`)."""
    df = snapshot.direction_table
    if df.is_empty():
        return "<p class='muted'>Insufficient history (&gt; 84 trading days required) for Industry Rotation scatter.</p>"

    rows = [
        r
        for r in df.to_dicts()
        if r.get("delta_lift") is not None and r.get("pace") is not None
    ]
    if not rows:
        return "<p class='muted'>No valid Δlift / pace pairs available.</p>"

    tier_colors = {"strong": "#16a34a", "neutral": "#64748b", "weak": "#dc2626"}
    tier_labels = {
        "strong": "Tier 1: Strong (z > +1.96)",
        "neutral": "Tier 2: Neutral",
        "weak": "Tier 3: Weak (z < -1.96)",
    }

    fig = go.Figure()
    for tier_key in ("strong", "neutral", "weak"):
        sub = [r for r in rows if r.get("tier") == tier_key]
        if not sub:
            continue
        fig.add_trace(
            go.Scatter(
                x=[float(r["pace"]) * 100.0 for r in sub],
                y=[float(r["delta_lift"]) for r in sub],
                mode="markers+text",
                name=tier_labels[tier_key],
                text=[
                    r["industry"]
                    if abs(float(r["delta_lift"])) >= 0.55 or abs(float(r["pace"]) * 100.0) >= 3.8
                    else ""
                    for r in sub
                ],
                textposition="top center",
                textfont=dict(size=10),
                marker=dict(
                    size=[max(9.0, min(26.0, float(r["fixed_base_n"]) ** 0.55)) for r in sub],
                    color=tier_colors[tier_key],
                    opacity=0.84,
                    line=dict(width=1.0, color="#ffffff"),
                ),
                customdata=[
                    (
                        r["industry"],
                        int(r["fixed_base_n"]),
                        float(r["lift_21d_ago_fixed"]),
                        float(r["lift_today_fixed"]),
                        float(r["med_21d"]) * 100.0 if r.get("med_21d") is not None else 0.0,
                        r.get("archetype", ""),
                    )
                    for r in sub
                ],
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[5]})<br>"
                    "Base: %{customdata[1]} | Lift: %{customdata[2]:.2f}x → %{customdata[3]:.2f}x<br>"
                    "Δlift: %{y:+.2f} | Pace: %{x:+.1f}% | 21d Med: %{customdata[4]:+.1f}%<extra></extra>"
                ),
            )
        )

    fig.add_hline(y=0.0, line_color="#64748b", line_dash="dash", line_width=1.0)
    fig.add_vline(x=0.0, line_color="#64748b", line_dash="dash", line_width=1.0)

    r_text = f"r = {snapshot.correlation_r:+.2f}" if snapshot.correlation_r is not None else "r = N/A"
    layout = {
        **_BASE_LAYOUT,
        "hovermode": "closest",
        "height": 430,
        "title": dict(
            text=f"Relative Share Shift (Δlift) vs. Absolute Speed (pace)  |  {r_text}",
            font=dict(size=13),
        ),
        "xaxis": dict(
            title="pace = 21d Median − (63d Median / 3)  [%]",
            ticksuffix="%",
            gridcolor="rgba(148,163,184,0.20)",
            zeroline=False,
        ),
        "yaxis": dict(
            title="Δlift (21-Trading-Day Fixed-Cohort Shift)",
            gridcolor="rgba(148,163,184,0.20)",
            zeroline=False,
        ),
        "legend": dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    }
    fig.update_layout(**layout)
    return fig.to_html(
        include_plotlyjs=False,
        full_html=False,
        config={"displayModeBar": False, "responsive": True},
    )
