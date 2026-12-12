# US Market Breadth & Industry Momentum Monitor — Complete Guide

Here is a complete walkthrough of what the project does, what every dashboard section and KPI card means, how the newly added **Breadth Spread** and **10Y-Validated Sector Swing Radar** work, practical trading strategies backed by our 10-year ETF backtest, deployment options, and how the codebase works under the hood.

---

## 1. What Information It Has (Header, 6 KPI Cards & 6 Dashboard Sections)

The monitor is modeled after the **Kelileo CUP Market Monitor** and extended with a **10-Year Validated Sector ETF Swing Radar**. Every trading day it answers four sequential questions:
1. *"Is the broad market healthy or stretched?"*
2. *"Where are we in the intermediate cycle?"*
3. *"Which SPDR Sector ETFs (`XLK`–`XLU`) have a statistically validated swing setup today?"*
4. *"Which specific industries are leading or rotating underneath?"*

When you open [site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html) (or your live GitHub Pages site), you get a **Date Switcher header**, **6 top KPI cards**, and **6 analytical sections**:

### Header Controls & Historical Date Switcher
- **Status Badge (`FINAL EOD` / `PRELIM` / `DEMO`):** Shows whether the report uses settled end-of-day data (`FINAL EOD`) or preliminary 16:20 ET data (`PRELIM`, where S&P 500 may temporarily show `(Proxy)`).
- **Date Archive Dropdown (`YYYY-MM-DD (Latest)`):** Lets you jump back to any archived trading day's complete interactive report (`site/YYYY-MM-DD/`), powered by `site/history.json`.
- **Theme & Export Controls:** One-click Light/Dark mode (automatically re-styles Plotly charts) and Print / Save PDF.

### The 6 Top KPI Cards (10-Second Market Snapshot)
1. **S&P 500 Close & Daily Chg %:** Official S&P 500 closing index level and 1-day percentage move (marked `(Proxy)` if temporarily estimated from `SPY` before official settlement). Compare this headline index move against what individual stocks did underneath.
2. **4% Pulse (`UP / DN`) & `10d Ratio`:**
   - **`UP 4%` (green):** Number of liquid US stocks closing `>= +4%` today (`>= 300` = strong institutional buying / breadth thrust).
   - **`DN 4%` (red):** Number of liquid US stocks closing `<= -4%` today (`>= 300` = heavy institutional selling / liquidation).
   - **`10d Ratio`:** 10-day rolling sum of `UP 4%` divided by 10-day rolling sum of `DN 4%`. `> 1.00` = buyers control short-term momentum (`>= 2.0` is strong); `< 1.00` = sellers in control (highlighted red).
3. **Breadth (`>20D / >50D`) & `Spread` *(New)*:**
   - **`% > 20D`:** Percentage of eligible stocks above their 20-day SMA (short-term ~1-month trend; `<= 10%` extreme washout, `<= 25%–30%` oversold, `>= 70%–90%` strong/overbought).
   - **`% > 50D`:** Percentage of eligible stocks above their 50-day SMA (intermediate ~2.5-month trend; `<= 20%` washout, `>= 70%–80%` broad bull).
   - **`Spread` (`% > 20D − % > 50D`):** Measures short-term breadth tension relative to the intermediate trend. Highlighted cyan/blue at `<= -8.0` (short-term pullback flush) and amber at `>= +8.0` (sharp short-term surge / divergence watch).
   - **`U_breadth` (`股票總數`):** Total US common stocks & ADRs passing `Close >= $5.00` and `Volume >= 300,000` (normally `1,800–2,800`).
4. **SPY / QQQ ATR Extension (`(Close − EMA50) / ATR14`):** "Rubber-band" gauge measuring how far `SPY` and `QQQ` are stretched above (`+`) or below (`-`) their 50-day EMA in units of 14-day Wilder ATR (`0.0` = on EMA50; `<= -2.0` = oversold flush trigger; `<= -5.0` / `>= +5.0` = extreme stretch).
5. **`動力股佔比` (MLI %):** Percentage of the Momentum Universe (`U_mom`) up `>= +20%` over the past 63 trading days (`MLT N / U_mom`), placed against 10-year historical cycle bands (`<= 4.1%` Extreme Washout, `4.1%–6.3%` Oversold, `6.3%–15.4%` Below Median, `15.4%–31.1%` Healthy Uptrend, `>= 39.4%` Euphoria).
6. **Rotation Corr `r(Δlift, pace)`:** Cross-sectional Pearson correlation (`-1.00` to `+1.00`) across all eligible industries (`base >= 20`) between relative share change (`Δlift`) and absolute price acceleration (`pace`). High positive (`+0.50` to `+1.00`) = clean rotation; near zero (`-0.35` to `+0.35`) = choppy/divergent tape where you must check `pace` alongside `Δlift` to avoid defensive illusions.

---

### Section 1 · Daily Breadth & Momentum Table (Last 42 Sessions)
Tracks the **Breadth Universe ($U_{\text{breadth}}$)**—US common stocks and ADRs with $\text{Close} \ge \$5.00$ and $\text{Volume} \ge 300{,}000$ shares (excluding ETFs, warrants, preferreds, rights, units, baby bonds, and closed-end funds):
- **S&P 500 Close & Chg %:** Marked with `*` during the 16:20 ET preliminary pass if using the `SPY`-return proxy.
- **`UP 4%` / `DN 4%`:** Light highlight on the winning side; **dark highlight at `>= 300`**.
- **`10d Ratio`:** Turns red when rounded `< 1.00` (sellers in control).
- **`% > 20D` & `% > 50D`:** Excludes recent IPOs (< 20 / < 50 bars) from both numerator and denominator; color-coded at oversold and overbought extremes.
- **`Spread` (`% > 20D − % > 50D`) *(New)*:** Highlights **cyan/blue at `<= -8.0`** (pullback zone when `% > 50D >= 45%`) and **amber at `>= +8.0`** (V-bottom thrust in recoveries, or divergence watch if `% > 50D < 50%` and `MLI %` is weak).
- **`SPY ATR` & `QQQ ATR`:** $(\text{Close} - \text{EMA}_{50}) / \text{Wilder\_ATR}_{14}$.
- **`MLT N`, `動力股佔比` (MLI %), `股票總數`:** Momentum leader count, percentage, and total breadth universe size.

### Section 2 · 4% Momentum Pulse Chart
An interactive Plotly diverging bar chart over the last ~65 trading days plotting `UP 4%` (green, above zero) and `DN 4%` (red, below zero), with dashed $\pm 300$ reference lines to spot institutional breadth thrusts and distribution clusters at a glance.

### Section 3 · Momentum Leader % (`動力股佔比`) & Cycle Bands
Tracks the **Momentum Universe ($U_{\text{mom}}$)**—US common stocks and ADRs with $\text{Close} \ge \$5.00$, **Dollar Volume $\ge \$5\text{M}$**, and at least 63 trading days of history:
- **Momentum Leader (`MLT N`):** Stocks with 63-trading-day return $R_{63} \ge +20\%$.
- **MLI % ($p_0$):** $K_t / N_t$, plotted over the last 6 months (~126 sessions) against shaded historical percentile bands: **P5 (`4.1%`) / P10 (`6.3%`)** washout, **Median (`15.4%`) – P90 (`31.1%`)** healthy uptrend, **P95 (`39.4%`)** euphoria.
- Uses the published 10-year reference bands until your local archive reaches **500+ point-in-time sessions** (`min_empirical_mli_days = 500`), then switches automatically to empirical point-in-time percentiles.

### Sector Swing Radar · 10Y-Validated ETF Playbook (2017–2026) *(New)*
Located right below Sections 2 & 3, this section translates raw breadth and momentum stats into **actionable SPDR Sector ETF (`XLK`–`XLU`) swing signals** built strictly from rules that survived our **10-year (`2017–2026`, `2,393` trading days)** real-ETF stress test:

1. **Market Swing Regime Banner:** Automatically classifies today's market into one of four regimes:
   - **`Deep Oversold Flush`** (`SPY ATR <= -2.0` OR `% > 20D <= 25%`): Offense mode — buy the **Top 3 `Lift` Sector ETFs** (21-day hold; 10Y `t = +2.59`, `64.0%` win rate, `+0.35%` alpha vs `SPY`).
   - **`Uptrend Breadth Pullback`** (`Breadth Spread <= -8.0` AND `% > 50D >= 45%`): Healthy dip zone — buy the **Top 3 Sector ETFs by internal `Sec Spread`** (15-day hold; 10Y `t = +2.30`).
   - **`Breadth Surge / Divergence Watch`** (`Breadth Spread >= +8.0` AND `% > 50D < 50%`): Caution flag — historically U-shaped (marks V-bottom bull thrusts when `MLI` rises, or distribution traps if `MLI` stalls); avoid chasing crowded leaders.
   - **`Normal Rotational Regime`**: Default state — focus selectively on **`Early Turnaround`** Sector ETFs (21-day hold; 10Y `t = +3.28`, `64.3%` win rate, `+0.67%` alpha vs `SPY`, Max DD `-15.8%`).
2. **Quick-Glance Signal Strip:** Three summary boxes showing today's **Active Buy Triggers**, **Early Rotation Watchlist**, and **Caution / Hard Avoid** ETFs at a glance.
3. **11-Sector ETF Swing Table (`XLK`, `XLF`, `XLV`, `XLI`, `XLY`, `XLB`, `XLRE`, `XLE`, `XLP`, `XLC`, `XLU`):**
   - Columns: `Lift`, `63d Med`, `Pace`, `Sec >20D`, `Sec Spread` (`Sec %>20D − Sec %>50D`), `Archetype`, **`Swing Signal`**, and **`Top L2D Stock Picks`**.
   - **Actionable Signal Badges:**
     - **`BUY: Oversold Flush`** — Top-3 `Lift` sector during a market flush (excluding `Defensive Illusion`).
     - **`BUY: Early Turnaround`** — Exact Section 5.3 `Early Turnaround` sector (`lift <= 0.65`, `63d med <= -5%`, `pace >= +1.5%`) when `DN 4% < 300`.
     - **`BUY: Uptrend Pullback`** — Top-3 internal `Sec Spread` sector during an uptrend market dip.
     - **`WATCH: Early Rotation`** — Emerging uncrowded turnaround (`lift <= 0.85`, `63d med < 0%`, `pace >= +1.5%`, `5d med > 0%`), *or* an `Early Turnaround` paused because heavy selling (`DN 4% >= 300`) hasn't cleared yet.
     - **`CAUTION: Crowded Leader`** — Sector tagged `True Broad Leader`; do **not** chase fresh 2–3 week longs (10Y 15d chasing CAGR was `-1.24%`); tighten stops on existing winners.
     - **`AVOID: Defensive Illusion`** — Hard avoid (10Y long CAGR `-0.11%`).
   - **Layer-2 `Top L2D Stock Picks`:** Lists up to 3 institutional-grade individual stocks per sector passing the validated `L2D` uncrowded turnaround screen: `Close >= $15`, `20d median $Vol >= $20M`, `ret_63d < +15%`, `ret_21d > 0%`, `ret_5d > 0%`, and `Close > 20 SMA`, ranked by highest individual `stock_pace` (`ret_21d − ret_63d / 3`).

### Section 4 · Industry Momentum — Level Table (59 Custom Equity Industries)
Ranks all industries with `base_n >= 20` (unclassified stocks and small industries `< 20` are summarized in the footer):
- **`滲透率%` ($p_i$):** Percentage of stocks in industry $i$ up `>= +20%` over 63 trading days.
- **`Lift` ($p_i / p_0$):** Relative concentration vs. the overall market (with inline bar and `1.00x` baseline tick).
- **Binomial `z`-score & FDR Significance:**
  $$z_i = \frac{k_i - n_i p_0}{\sqrt{n_i p_0 (1 - p_0)}}$$
  Split into **Tier 1 Strong** ($z > +1.96$, sorted by lift $\downarrow$), **Tier 2 Noise Band** ($-1.96 \le z \le +1.96$), and **Tier 3 Weak** ($z < -1.96$, sorted by lift $\uparrow$). Marks `*` for $|z| > 1.96$ and `**` for Benjamini–Hochberg FDR $q < 0.05$.
- **`Streak`:** Consecutive trading days in the `strong` (`+Nd`) or `weak` (`-Nd`) tier.
- **`季度 MEDIAN`:** Median 63-day return across *all* stocks in the industry (exposes narrow-breadth traps).
- **Playbook Signal Badge & Interactive Filters:** Automatically classifies each industry (`True Broad Leader`, `Broad Leader`, `Narrow-Breadth Trap`, `Defensive Illusion`, `Fading Leader`, `Early Turnaround`, `Lagging Industry`, `Neutral`) with live search and Tier/Archetype filters.

### Section 5 · Industry Momentum — Direction (`Δlift` & `pace`)
Measures **where leadership is rotating over the past 21 trading days** via an interactive quadrant scatter plot (`pace` vs. `Δlift`) plus Top 10 Strengthening and Weakening tables:
- **Fixed-Cohort `Δlift`:** Locks today's eligible stocks that also have valid prices at $t - 21$ and $t - 84$ (excluding recent IPOs), computing $\text{lift}_{i, t} - \text{lift}_{i, t-21}$.
- **`pace`:** $\text{median}(R_{21}) - \frac{\text{median}(R_{63})}{3}$ — measures whether 1-month return velocity is accelerating or decelerating relative to the 3-month run-rate.
- **4 Quadrants:** Top-Right = True Acceleration (`Δlift > 0, pace > 0`); Top-Left = Defensive / "Falling-Less" Illusion (`Δlift > 0, pace < 0`); Bottom-Left = Fading Former Leaders (`Δlift < 0, pace < 0`); Bottom-Right = Early Turnarounds (`low lift, pace > 0`).
- **Low-Correlation Alert Banner:** Automatically warns when $|r(\Delta\text{lift}, \text{pace})| < 0.35$.

---

## 2. 10-Year Backtest Findings & Actionable Swing Strategies

Before adding the **Sector Swing Radar**, we backtested all dashboard indicators with strict anti-look-ahead discipline (**next-day open entry `Open[t+1]`**, `Close[t+H]` exit, `10 bps` round-trip cost for ETFs, `20 bps` for single stocks) across both **2026 (`5,543` stocks)** and **10 full years (`2017–2026`, `2,393` sessions) on actual dividend+split-adjusted SPDR Sector ETFs (`XLK`–`XLU` + `SPY`)**.

### Key Empirical Findings
- **What survived 10 full years (included in the Radar):**
  1. **`Early Turnaround` (21d hold):** `115` trades, **`64.3%` win rate**, **`+1.98%` avg net/trade**, **`+0.67%` excess alpha vs `SPY`**, Profit Factor **`2.27`**, **`t = +3.28` (`p < 0.001`)**, Max DD **`-15.78%`** (less than half of `SPY`'s `-33.79%`), positive in **8/10 years** and positive alpha in both bull and bear/chop years.
  2. **`Deep Oversold Flush` → Top-3 `Lift` ETFs (21d hold):** `111` trades, **`64.0%` win rate**, **`+1.87%` avg net/trade**, **`+0.35%` alpha vs `SPY`**, PF **`1.94`**, **`t = +2.59`**, invested only `32.5%` of the time.
  3. **Hard Avoids:** Chasing **`True Broad Leader`** for 15d actually **lost money over 10 years (`-1.24%/yr` CAGR, `-0.36%` alpha/trade)** even during a `+13.83%/yr` `SPY` bull market; **`Defensive Illusion`** returned `-0.11%/yr` CAGR (`-0.37%` alpha/trade).
  4. **Sector ETFs vs. Single Stocks (Layer 2):** Buying the Sector ETF beat **11 of 12** single-stock selectors on Sharpe ratio and cut drawdown roughly in half. The only single-stock filter that beat the ETF (`+15.42%` vs `+11.51%` in 2026) was **`L2D` (Uncrowded Early-Turnaround Stocks)**—now displayed directly in the Radar.
- **What failed out-of-sample (intentionally excluded from automated short alerts):**
  - Mechanical shorting on `Breadth Spread >= +8` worked in Oct 2026, but **lost money over 2017–2025 (`34.9%` win rate, `-1.59%` CAGR)** because large positive spreads often mark V-bottom bull thrusts (e.g., April 2020). Naked shorting `Defensive Illusion` also lost `-2.87%/yr` in a secular bull market—use it strictly as a **Do Not Buy** filter.

### 3 Concrete Strategies You Can Follow

| Strategy | Best For | 10-Year Real ETF Result (`2017–2026`) | Simple Execution Rules |
| :--- | :--- | :--- | :--- |
| **1. `SPY` Core + 2-Signal Swing Overlay** | Maximum long-term growth beating `SPY` | **`+16.89%` CAGR** vs `SPY` `+13.83%` (`t = +3.63`, Sharpe `0.93`, beat `SPY` by `+12.4%` in 2022 & `+13.4%` in 2026) | Keep idle funds in `SPY` (3 equal slots of `~33%`). When the Radar fires **`BUY: Oversold Flush`** or **`BUY: Early Turnaround`**, swap 1 slot from `SPY` into that Sector ETF at next open; hold **21 trading days**, then return to `SPY`. |
| **2. Low-Drawdown Tactical Swing** | Downside protection / conservative swing trading | **`+12.83%` CAGR** (with 3% T-bills idle), **9/10 positive years**; `Early Turnaround` alone had **`-15.8%` Max DD** (vs `SPY -33.8%`) | Keep idle slots in cash / T-bills (`SGOV`/`BIL`). Deploy `1/3` per slot only on **`BUY: Early Turnaround`** or **`BUY: Oversold Flush`**, hold **21 trading days** (optional `-5%` ETF stop-loss), then return to cash. |
| **3. Sector ETF + Optional `L2D` Stock Booster** | Active traders seeking higher pullback upside | `L2D` beat Sector ETF (`+15.42%` vs `+11.51%` in 2026; `+9.12%` with `-7%` stop) | Keep `70%–80%` in Sector ETFs. Only on **`BUY: Uptrend Pullback`** or **`BUY: Oversold Flush`**, put `20%–30%` into 2–3 **`Top L2D Stock Picks`** from that sector (skip imminent earnings; enforce a **`-7%` stop-loss**). |

### 3 Golden Rules to Never Break
1. **Do not chase `CAUTION: Crowded Leader` (`True Broad Leader`)** for fresh 2–3 week swing longs—use it to tighten stops on winners you already hold.
2. **Never buy `AVOID: Defensive Illusion`**—it looks strong only because other sectors fell harder.
3. **Respect the 3-slot cap and never force trades on quiet days**—staying in `SPY` or cash when the Radar shows no active triggers is half the edge.

---

## 3. Live Walkthrough Example (`2026-12-07` Local Snapshot)

Here is how to read a real generated report ([site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html) / [site/summary.json](file:///c:/Users/User/Documents/market_indicator/site/summary.json)) on `2026-12-07`:
- **Headline & Breadth:** S&P 500 closed at `7,222.54` (`-1.02%`), `4% Pulse` was `73 UP / 345 DN` (heavy selling `>= 300`, though `10d Ratio` stayed `2.06`), `% > 20D / % > 50D` sat at `49.0% / 48.5%` (`Spread: +0.5`, neutral), `SPY / QQQ ATR Ext` was `-1.90 / -2.11` (`SPY` just `0.10` ATR above the `-2.0` Oversold Flush threshold!), and `MLI %` was `11.9%` (`309 / 2,586`, Below Median).
- **Sector Swing Radar:**
  - Regime: **`Normal Rotational Regime`** (`Spread +0.5`, `SPY ATR -1.90` not yet `<= -2.0`).
  - Top row: **`XLE` (Energy)** has `lift = 0.14x`, `63d med = -9.8%`, `pace = +3.2%`, `Sec Spread = +16.8`, and archetype **`Early Turnaround`**. Because `DN 4% = 345 >= 300` today, the panic guard automatically holds it as **`WATCH: Early Rotation`** (*wait for selling pressure to drop below 300 before entering*) and surfaces its Top 3 `L2D` stock candidates (`KGS`, `KNTK`, `WMB`).
- **Sections 4 & 5 (`40` eligible industries, `0.00%` unclassified):** `r(Δlift, pace) = +0.01` triggers the divergence banner—telling you not to trust `Δlift` alone (`Building Products & Materials` had `Δlift +1.25` but negative `pace -2.3%`, whereas `Computer & Hardware` had both `Δlift +1.08` and strong `pace +6.2%`).

### Practical 2-Minute Daily Reading Routine
1. **Check KPI Cards & Sections 1–2:** Check `Breadth Spread`, `SPY ATR`, `10d Ratio`, and whether `DN 4% >= 300` panic selling is active.
2. **Check Section 3 (`MLI %`):** Gauge overall cycle positioning between `P5` (`4.1%`) and `P95` (`39.4%`) to calibrate position sizing.
3. **Check the `Sector Swing Radar`:** Act on **`BUY: Oversold Flush`** / **`BUY: Early Turnaround`** Sector ETFs (21d hold), keep **`WATCH: Early Rotation`** on your radar for tomorrow, and respect **`CAUTION: Crowded Leader`** / **`AVOID: Defensive Illusion`** guards.
4. **Drill into Sections 4 & 5:** Confirm which underlying industries drive sector strength (`**` FDR-significant with positive `季度 MEDIAN` and `pace`) and watch for `Early Turnaround` industries emerging in the bottom-right quadrant.

---

## 4. How to Use It (Day-to-Day Commands)

All commands run from `c:\Users\User\Documents\market_indicator` using `.venv\Scripts\python.exe -m src.main --mode <mode>`:

| Mode | When to Run | What It Does |
| :--- | :--- | :--- |
| `demo` | Anytime (0 keys) | Generates 2,256 synthetic stocks (260 days) and renders [site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html). |
| `bootstrap` | Once at setup | Syncs Nasdaq Trader + SEC EDGAR SIC codes (with bundled `sec_sic_seed.csv.gz` fallback), downloads 200 trading days of SIP bars (+ 260 days for `SPY`/`QQQ`), fetches S&P 500 closes, and renders the dashboard. |
| `prelim` | Mon–Fri ~16:19 ET | Pulls trailing 5 days of Alpaca SIP bars (after 15-min delay clears), computes analytics + Swing Radar, marks `PRELIM`, and publishes the dashboard. |
| `eod` | Mon–Fri ~21:37 ET | Re-fetches trailing bars for late closing prints, pulls official S&P 500 close, overwrites the day's report as `FINAL EOD`, and optionally sends Telegram/Discord digests (`--notify`). |
| `weekly-refresh` | Sundays | Refreshes the Nasdaq Trader ticker universe, queries EDGAR only for newly listed CIKs, and re-fetches 140 trading days with `adjustment=split` to eliminate split drift. |
| `render` | Anytime locally | Re-computes analytics + Swing Radar and re-renders HTML from local Parquet files with zero API calls. |

Useful flags: `--date YYYY-MM-DD`, `--days N` (override bootstrap window), `--render-history N` (re-render last `N` archived dates into the Date Switcher), `--reclassify` (re-apply updated SIC/override rules), `--notify`, `--skip-health-guard`, and `--check-schedule` (state-based idempotent guard used by CI).

---

## 5. Do You Need to Deploy It?

**No — deployment is completely optional.** You have two ways to run it:

1. **100% Local on Windows (Zero Deployment):**
   - Run `bootstrap`, `prelim`, `eod`, and `weekly-refresh` manually or via **Windows Task Scheduler**.
   - Everything is saved locally in `data/` and [site/index.html](file:///c:/Users/User/Documents/market_indicator/site/index.html). Double-click `site/index.html` to view it in your browser.
2. **Automated Cloud Hosting on GitHub (Free \$0/mo, No PC Needed):**
   - Push the repo to GitHub, add your secrets (`ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `SEC_USER_AGENT`), and enable **Settings → Pages → Source: GitHub Actions**.
   - [daily_monitor.yml](file:///c:/Users/User/Documents/market_indicator/.github/workflows/daily_monitor.yml) runs automatically after US market close (`16:19 ET` prelim, `21:37 ET` final EOD, and Sundays). Its **state-based `--check-schedule` guard** is immune to multi-hour GitHub Actions cron delays and automatically backfills up to 5 missed trading sessions.
   - Persistent Parquet data is stored in a prerelease **GitHub Release (`data-latest`)** as `data-latest.tar.gz` (keeping Git history clean), and `site/` (including all historical `YYYY-MM-DD/` snapshots) is deployed live to GitHub Pages.

---

## 6. Technical Deep Dive into the Codebase

### Directory Map
```text
market_indicator/
├── config/
│   ├── settings.py                     # Pydantic-settings config & thresholds
│   ├── sic_industry_map.csv            # 4-digit SIC -> 59 industries (3 priority tiers)
│   ├── sec_sic_seed.csv.gz             # Bundled public SEC SIC seed (5,535 tickers; CI 403 fallback)
│   └── ticker_industry_overrides.csv   # Explicit ADR/IPO industry overrides
├── src/
│   ├── main.py                         # CLI, state-based schedule guard & pipeline orchestrator
│   ├── ingest/
│   │   ├── rate_limit.py               # Thread-safe TokenBucketRateLimiter + retry/backoff
│   │   ├── calendar_utils.py           # NYSE (XNYS) calendar + SIP settlement time helpers
│   │   ├── nasdaq_dir.py               # Keyless Nasdaq Trader universe + regex/CEF filtering
│   │   ├── sic_mapper.py               # Precedence SIC lookup + ticker normalization
│   │   ├── edgar_client.py             # Keyless SEC EDGAR CIK->SIC + Parquet cache + seed fallback
│   │   ├── alpaca_client.py            # Batched Alpaca /v2/stocks/bars (SIP-settled clamping)
│   │   ├── sp500_client.py             # 3-tier S&P 500 cascade (^GSPC -> FRED CSV -> SPY proxy)
│   │   ├── storage.py                  # Atomic Parquet writes + DuckDB Hive queries
│   │   ├── backfill.py                 # bootstrap, daily update, weekly split refresh
│   │   └── demo_data.py                # Deterministic 2,256-ticker synthetic generator
│   ├── analytics/
│   │   ├── features.py                 # DuckDB SQL rolling windows + Wilder ATR14 / EMA50
│   │   ├── breadth.py                  # Sections 1-3 + Breadth Spread + MLI bands + health guards
│   │   ├── swing_radar.py              # 10Y-validated 11-Sector ETF Swing Radar + L2D stock picks
│   │   └── industry.py                 # Sections 4-5 + BH-FDR + streaks + archetypes
│   └── render/
│       ├── charts.py                   # Plotly diverging bar, MLI band, & rotation scatter
│       ├── html_report.py              # Jinja2 renderer + archive sync + summary.json + history.json
│       ├── notify.py                   # Telegram & Discord digest formatter/sender
│       └── templates/dashboard.html.j2 # Self-contained light/dark + Date Switcher + print-PDF UI
└── tests/                              # 22 pytest unit & end-to-end tests
```

### Key Engineering Details
1. **Universe Construction (`nasdaq_dir.py` → `edgar_client.py`):**
   - `NasdaqDirectoryClient` downloads `nasdaqlisted.txt` and `otherlisted.txt`, normalizes share classes (`BRK B` → `BRK.B`), rejects special suffixes (`$`, `+`, `=`, `^`, `-W`, `-P`, `-U`, `-R`), and filters out preferreds, baby bonds, notes, and closed-end funds while preserving REITs.
   - `SecEdgarClient` enriches tickers with 4-digit SIC codes at $\le 8\text{ req/sec}$ only for uncached CIKs (checkpointing `data/cik_sic_cache.parquet`), and degrades gracefully to the bundled `config/sec_sic_seed.csv.gz` if cloud runner IPs receive SEC HTTP `403`. `SicIndustryMapper` resolves codes by `(priority, span)`, with `ticker_industry_overrides.csv` taking final precedence.
2. **Rate-Limited Bar Ingestion (`alpaca_client.py` & `sp500_client.py`):**
   - `AlpacaBarsClient` batches 100 symbols/request on daily runs and 25 symbols/request on backfills (chunking by calendar year if $> 370$ days), always exhausting `next_page_token`. `_safe_end_iso()` clamps `end` to the last settled NYSE close (`session_close + 16m`) to satisfy Alpaca Free Basic `feed=sip`.
   - `Sp500Client` runs `yfinance` (`^GSPC`) for fast closes, then merges FRED's keyless `fredgraph.csv?id=SP500` with `keep="last"` so official FRED prints always win.
3. **Storage, Feature Engineering & Swing Radar (`storage.py`, `features.py`, `breadth.py`, `swing_radar.py`):**
   - Bars live in Hive-partitioned Zstd Parquet files (`data/bars/year=YYYY/bars.parquet`) queried via DuckDB with predicate pushdown.
   - `compute_stock_features()` computes `ret_1d` (with a 12-calendar-day gap guard), `sma_20`, `sma_50`, `ret_5d`, `ret_21d`, `ret_63d`, and `ret_63d_lag21` in one DuckDB SQL window pass; `EMA_50` and `Wilder ATR_14` run in NumPy.
   - `compute_daily_breadth()` adds `breadth_spread = pct_above_20d - pct_above_50d`, and `compute_sector_swing_radar()` computes all 11 sectors' breadth, lift, fixed-cohort `Δlift`, `pace`, archetypes, 10Y-validated action signals, and trailing 20-day median-dollar-volume `L2D` stock picks strictly point-in-time.
4. **Safety Guards, Archives & Outputs (`breadth.py`, `html_report.py`, `main.py`):**
   - `validate_health_guards()` asserts `breadth_universe_n >= 1500` and valid `SPY`/`QQQ` closes before publishing.
   - Outputs are written to `data/outputs/daily_breadth.parquet`, `data/outputs/daily_breadth.csv`, `data/outputs/industry_daily.parquet`, and dated archives under `data/outputs/reports/YYYY-MM-DD/`, then synced completely into `site/` (`index.html`, `summary.json`, `history.json`, and all `site/YYYY-MM-DD/` folders).
