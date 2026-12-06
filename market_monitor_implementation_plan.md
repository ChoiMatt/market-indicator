# US Stock Market Breadth & Industry Momentum Monitor: Free-Tier ($0/mo) Implementation Plan

This specification is a complete engineering blueprint and analytical guide for building an automated, near-zero-delay US stock market breadth and industry momentum monitor modeled after the **Kelileo CUP Market Monitor**—using a **$0/month free API stack**. You can hand this document directly to a coding agent to scaffold and implement the system.

---

## 1. System Architecture & Eliminating Report Delay

To eliminate the manual publishing delays and broker login failures (such as Interactive Brokers session expirations) seen in blog-hosted monitors, the pipeline runs automatically right after the US market close using login-free REST APIs.

### Automated Daily Pipeline Flow

1. **Scheduled Trigger (GitHub Actions / Cloud Cron / Local Scheduler)**
   - **Pass 1 — Fast Post-Close Run (16:20 ET / 05:20 HKT Standard Time, 04:20 HKT Daylight Time):** Pulls full-market consolidated SIP daily closing bars via [Alpaca Market Data API (Free Basic)](https://docs.alpaca.markets/us/docs/about-market-data-api) right after its 15-minute delay window clears ([Alpaca Forum](https://forum.alpaca.markets/t/iex-or-sip-with-a-free-account/17141)). Generates and publishes the full dashboard within ~1–2 minutes.
   - **Pass 2 — Evening Reconciliation Run (20:30 ET / 09:30 HKT Standard Time, 08:30 HKT Daylight Time):** Re-fetches the day's bars to capture any late closing prints/settlements, pulls the official S&P 500 closing print from [FRED `SP500`](https://fred.stlouisfed.org/series/sp500), and overwrites the preliminary report cleanly.
   - **Weekly Metadata Sync (Sundays):** Refreshes the active US Common Stock + ADR ticker list and 4-digit SIC industry mappings from [Massive.com Stocks Basic (Free)](https://massive.com/docs/rest/stocks/tickers) and [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces).
2. **Storage Layer (DuckDB + Partitioned Parquet)**
   - Stores daily OHLCV bars in Parquet files (`data/bars/year=YYYY/*.parquet`), queried via DuckDB for sub-second rolling window calculations (20d/50d SMA, 14d ATR, 5d/21d/63d returns) across up to 10 years of history.
3. **Analytics Engine (`breadth.py`, `industry.py`)**
   - Computes the Daily Breadth & Momentum table, 4% Momentum Pulse series, Momentum Leader % (with 10-year historical percentile bands), Industry Level Table (`lift`, `z-score`, `quarterly median`), and Industry Direction Table (`Δlift`, `pace`, correlation).
4. **Presentation & Delivery (`render_report.py`)**
   - Renders a self-contained interactive HTML dashboard (hostable free on GitHub Pages / Cloudflare Pages) and optionally exports a print-ready PDF plus a Telegram/Discord/Email digest.

---

## 2. Free ($0/Month) Market Data Stack

### Recommended $0/Month Architecture

| Role | Provider & Plan | Cost | Key Endpoints & Limits | Notes & Implementation Rules |
| :--- | :--- | :--- | :--- | :--- |
| **Daily OHLCV Bars (All US Stocks + `SPY`/`QQQ`)** | **[Alpaca Market Data (Free Basic)](https://docs.alpaca.markets/us/docs/about-market-data-api)** | **$0/mo** | [`GET /v2/stocks/bars`](https://docs.alpaca.markets/us/reference/stockbars)<br>**200 req/min**, no daily cap ([Rate Limits](https://alpaca.markets/support/usage-limit-api-calls)) | Works with free paper-trading API keys ([Alpaca FAQ](https://forum.alpaca.markets/t/key-limitations-on-paper-trading-keys/17789)). Pass `feed=sip` explicitly to get full consolidated market volume (not IEX-only). Only the most recent 15 minutes are restricted, so full daily close bars are available at **16:16 ET**. History goes back to 2016 (~10 years). |
| **Ticker Universe Filter (`CS` / `ADRC`, no ETFs)** | **[Massive.com (Stocks Basic)](https://massive.com/pricing)** | **$0/mo** | [`GET /v3/reference/tickers`](https://massive.com/docs/rest/stocks/tickers)<br>**5 req/min** ([REST FAQs](https://massive.com/knowledge-base/categories/rest)) | Sync once per week (~10 paginated calls of 1,000 tickers = ~2 minutes). Filter `market=stocks`, `locale=us`, `active=true`, and `type IN ('CS', 'ADRC')` to cleanly exclude ETFs, ETNs, warrants, preferreds, and units. |
| **Industry Classification (`SIC` Codes)** | **[SEC EDGAR API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)** (+ Massive fallback) | **$0/mo** | [`company_tickers.json`](https://www.sec.gov/file/company-tickers) + `data.sec.gov/submissions/CIK{cik}.json`<br>**10 req/sec** | Free official `sic` codes ([SIC Lookup Guide](https://edgarscout.com/sic-code/)). **Must** send a valid `User-Agent: AppName contact@email.com` header. Cache locally and only query new/missing tickers weekly. Map 4-digit SIC codes to ~46 custom industries via `config/sic_industry_map.csv`. |
| **S&P 500 Index Close** | **[FRED (St. Louis Fed)](https://fred.stlouisfed.org/series/sp500)** | **$0/mo** | Series `SP500` (REST API) | 10-year rolling daily history, zero interactive login drops (replaces Interactive Brokers). |

### Alternative 1-Call Free Option (Simpler, Overnight Delay)

If you prefer **1 single HTTP request per day** instead of batching ~50 Alpaca requests—and do not mind waiting until midday HKT—you can use **[Massive.com Stocks Basic ($0/mo)](https://massive.com/pricing)** for prices too via [`GET /v2/aggs/grouped/locale/us/market/stocks/{YYYY-MM-DD}`](https://massive.com/docs/rest/stocks/aggregates/daily-market-summary):
- **Trade-offs:** Daily bars unlock **after midnight ET** (~13:00 HKT Standard / 12:00 HKT Daylight per [Massive REST FAQs](https://massive.com/knowledge-base/categories/rest)), and history is capped at **2 years** (meaning Momentum Leader % uses 2-year percentile bands instead of 10-year bands).

### Why Broker APIs (Futu OpenAPI & IBKR TWS) Are Excluded

- **Futu OpenAPI (`FutuOpenD`):** Enforces a rolling **Historical Candlestick Quota** tiered by account assets/trading volume (entry tiers cap at ~100 stocks per rolling window per [Futu HK Quote Rights](https://www.futuhk.com/en/support/topic1_459)), making 2,500–5,000 ticker scans impossible, and requires a local `FutuOpenD` daemon.
- **Interactive Brokers (IBKR TWS / Client Portal API):** Defaults to **100 concurrent market data lines** ([IBKR Web API](https://www.interactivebrokers.com/campus/ibkr-api-page/web-api-trading/)), imposes strict historical pacing limits ([IBKR Pacing Guide](https://www.interactivebrokers.com/campus/ibkr-quant-news/ibkr-api-historical-data-how-to-download-bars-without-pacing-violations/)), and requires periodic manual re-login—the exact failure that broke the original blog's S&P 500 fetch.

### Critical Data Integrity Rules (Must Implement)

1. **Alpaca Batching & Pagination:** Pass 100 comma-separated symbols per call to `GET /v2/stocks/bars?symbols=...&timeframe=1Day&feed=sip&adjustment=split&limit=10000`. A 5,000-ticker daily update takes ~50 calls (~15 seconds, well below the 200 req/min cap). Always loop on `next_page_token` until `null`. For multi-year backfills, batch 20–25 symbols per call across 1-year date chunks.
2. **Split-Adjustment Consistency:** Because appending daily `adjustment=split` bars incrementally causes price jumps whenever a company later splits, either (a) pull `adjustment=split` for a rolling trailing 90-day window on a weekly reconciliation job, or (b) store `adjustment=raw` bars alongside corporate split factors and adjust dynamically in DuckDB.
3. **Trading Calendar Awareness:** Use `exchange_calendars` (NYSE `XNYS`) so the pipeline skips US market holidays and handles early-close days cleanly.

---

## 3. Exact Mathematical Specifications

The coding agent must implement these exact formulas and universe rules.

### 3.1 Stock Universes (Two Separate Filters)

The original monitor uses **two slightly different liquidity filters** for Market Breadth vs. Momentum Leaders:

| Universe | Security Types | Price Filter (Close $C_t$) | Liquidity Filter | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **Breadth Universe ($U_{\text{breadth}}$)** | US Common Stocks (`CS`) + ADRs (`ADRC`), no ETFs | $C_t \ge \$5.00$ | Daily Share Volume $V_t \ge 300,000$ shares | Daily Breadth Table (`UP 4%`, `DN 4%`, `10d Ratio`, `% > 20D`, `% > 50D`, `股票總數`) |
| **Momentum Universe ($U_{\text{mom}}$)** | US Common Stocks (`CS`) + ADRs (`ADRC`), no ETFs | $C_t \ge \$5.00$ | Daily Dollar Volume $C_t \times V_t \ge \$5,000,000$ | Momentum Leaders (`MLT N`, `動力股佔比`) & all Industry Momentum tables |

### 3.2 Section 1 & 2: Daily Breadth & 4% Momentum Pulse

For each trading day $t$ and every stock $j \in U_{\text{breadth}, t}$ (using split-adjusted prices for returns and moving averages):

- **Daily Return:** $r_{j,t} = \frac{C_{j,t}}{C_{j,t-1}} - 1$
- **`UP 4%`:** $\sum_{j \in U_{\text{breadth}, t}} \mathbb{I}(r_{j,t} \ge +0.04)$
- **`DN 4%`:** $\sum_{j \in U_{\text{breadth}, t}} \mathbb{I}(r_{j,t} \le -0.04)$
- **`10-Day Ratio`:**
  $$\text{Ratio}_{10, t} = \frac{\sum_{k=0}^{9} \text{UP4\%}_{t-k}}{\sum_{k=0}^{9} \text{DN4\%}_{t-k}}$$
- **`% > 20D` / `% > 50D`:** Percentage of $U_{\text{breadth}, t}$ where $C_{j,t} > \text{SMA}_{20}(C_j)_t$ and $C_{j,t} > \text{SMA}_{50}(C_j)_t$ (require at least 20 / 50 valid prior trading days).
- **`SPY ATR` & `QQQ ATR` Extension:**
  $$\text{ATR\_Ext}_t = \frac{C_t - \text{EMA}_{50}(C)_t}{\text{ATR}_{14, t}}$$
  where $\text{ATR}_{14}$ is Wilder's 14-day Average True Range of True Range $\text{TR}_t = \max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|)$.

**Visual Conditional Formatting Thresholds (from Reference PDF):**
- `UP 4%` / `DN 4%`: Dark highlight when $\ge 300$; light highlight when $< 300$ (colored by whichever side dominates).
- `10-Day Ratio`: Red highlight when $< 1.00$.
- `% > 20D`: Extreme low $\le 10\%$, low $\le 30\%$, high $\ge 70\%$, extreme high $\ge 90\%$.
- `% > 50D`: Extreme low $\le 20\%$, low $\le 30\%$, high $\ge 70\%$, extreme high $\ge 80\%$.
- `SPY / QQQ ATR`: Highlight if $\ge +5.0$ (overextended) or $\le -5.0$ (oversold).

### 3.3 Section 3: Momentum Leaders (`動力股`) & Historical Percentiles

For each stock $j \in U_{\text{mom}, t}$ with at least 63 trading days of history:

- **Quarterly Return (63 trading days):** $R_{63, j, t} = \frac{C_{j,t}}{C_{j,t-63}} - 1$
- **Momentum Leader Flag:** $M_{j,t} = \mathbb{I}(R_{63, j, t} \ge +0.20)$
- **`MLT N`:** $K_t = \sum_{j \in U_{\text{mom}, t}} M_{j,t}$
- **Market Momentum Leader % (`動力股佔比`):** $p_{0,t} = \frac{K_t}{N_t}$, where $N_t = |U_{\text{mom}, t}|$
- **Historical Percentile Bands:** Compute the 5th, 10th, 50th (median), 90th, and 95th percentiles of daily $p_{0}$ over the available history (up to 10 years / ~2,520 trading days via Alpaca SIP history since 2016; reference benchmarks in PDF: 5th = 4.1%, 10th = 6.3%, median = 15.4%, 90th = 31.1%, 95th = 39.4%).

### 3.4 Section 4: Industry Momentum — Level Table

For each industry $i$ with stock count $n_i$ (`BASE`) and momentum leader count $k_i$ on day $t$:

- **Eligibility Filter:** Exclude industries with $n_i < 20$ and exclude unclassified stocks from ranking (report unclassified count, %, and median return in the table footer).
- **Industry Penetration (`滲透率%`):** $p_i = \frac{k_i}{n_i}$
- **`lift` (Relative Breadth Multiplier):**
  $$\text{lift}_i = \frac{p_i}{p_0}$$
- **Binomial `z`-score (Statistical Significance):**
  $$z_i = \frac{k_i - n_i p_0}{\sqrt{n_i p_0 (1 - p_0)}}$$
  *(Handle edge case $p_0 = 0$ or $p_0 = 1$ by setting $z_i = 0$.)*
  - **Tier 1 (Statistically Significantly Strong):** $z_i > +1.96$ (sorted by `lift` descending)
  - **Tier 2 (Not Significant / Noise Band):** $-1.96 \le z_i \le +1.96$ (sorted by `lift` descending)
  - **Tier 3 (Statistically Significantly Weak):** $z_i < -1.96$ (sorted by `lift` ascending)
- **Quarterly Median (`季度 MEDIAN`):**
  $$\text{Med}_{63, i} = \text{median}_{j \in \text{Industry } i}(R_{63, j, t})$$
  Computed across **all** stocks in industry $i$ (not just momentum leaders).

### 3.5 Section 5: Industry Momentum — Direction (`Δlift` & `pace`)

1. **Fixed-Cohort `Δlift` (21-Trading-Day Relative Share Shift):**
   - Lock today's eligible stock cohort $U_{\text{mom}, t}$, then filter to stocks that also have valid prices at $t - 21$ and $t - 84$ (so both $R_{63, j, t}$ and $R_{63, j, t-21}$ exist; newly listed stocks are excluded and noted in the footer).
   - Compute today's lift $\text{lift}_{i, t}$ on this fixed cohort using $p_{0, t}$.
   - Compute the 21-day-ago lift $\text{lift}_{i, t-21}$ on the **exact same fixed cohort** using $M_{j, t-21} = \mathbb{I}(R_{63, j, t-21} \ge +0.20)$ and that day's market baseline $p_{0, t-21}$.
   - $$\Delta\text{lift}_i = \text{lift}_{i, t} - \text{lift}_{i, t-21}$$
2. **`pace` (Absolute Return Acceleration):**
   - Compute 21-day return $R_{21, j, t} = \frac{C_{j,t}}{C_{j,t-21}} - 1$ and 5-day return $R_{5, j, t} = \frac{C_{j,t}}{C_{j,t-5}} - 1$ for every stock in industry $i$.
   - $$\text{pace}_i = \text{median}_{j \in i}(R_{21, j, t}) - \frac{\text{median}_{j \in i}(R_{63, j, t})}{3}$$
3. **Cross-Sectional Correlation:**
   - Compute Pearson correlation $r(\Delta\text{lift}, \text{pace})$ across all eligible industries (`base >= 20`).

---

## 4. Engineering Blueprint for the Coding Agent

### Recommended Tech Stack

- **Language:** Python 3.11+
- **Data Processing:** `polars` (or `pandas`) + `duckdb` + `pyarrow` (Parquet)
- **HTTP & Scheduling:** `httpx` (with token-bucket rate limiter & retry/backoff), `exchange_calendars`, `pydantic-settings`
- **Visualization & Reporting:** `plotly` (interactive HTML charts) or `matplotlib`, `jinja2` (HTML templating), `weasyprint` or Playwright/Chromium (optional PDF export)
- **Automation & Hosting:** GitHub Actions (`.github/workflows/daily_monitor.yml`) publishing static HTML to GitHub Pages (100% free).

### Suggested Project Structure

```text
market-monitor/
├── config/
│   ├── settings.py              # API keys (ALPACA, MASSIVE, FRED, SEC_USER_AGENT)
│   └── sic_industry_map.csv     # 4-digit SIC -> ~46 custom industry buckets
├── data/
│   ├── bars/                    # Partitioned Parquet by year (SIP daily OHLCV)
│   ├── tickers.parquet          # Active CS/ADRC tickers + SIC + custom industry
│   ├── sp500.parquet            # Daily S&P 500 close from FRED
│   └── outputs/
│       ├── daily_breadth.parquet
│       ├── industry_daily.parquet
│       └── reports/YYYY-MM-DD/  # index.html, report.pdf, summary.json
├── src/
│   ├── ingest/
│   │   ├── alpaca_client.py     # Batched /v2/stocks/bars (feed=sip, 200 req/min)
│   │   ├── massive_ref.py       # Weekly /v3/reference/tickers (CS/ADRC filter)
│   │   ├── edgar_client.py      # Free SEC EDGAR CIK -> SIC lookup (10 req/sec)
│   │   ├── fred_client.py       # Free SP500 index series
│   │   └── backfill.py          # Initial 120d fast bootstrap + optional multi-yr backfill
│   ├── analytics/
│   │   ├── features.py          # Rolling SMA20/50, EMA50, ATR14, 5d/21d/63d returns
│   │   ├── breadth.py           # Sections 1, 2, 3 calculations
│   │   └── industry.py          # Sections 4, 5 (lift, z, median, Δlift, pace)
│   ├── render/
│   │   ├── charts.py            # 4% Pulse diverging bar + MLI percentile line chart
│   │   ├── html_report.py       # Jinja2 full dashboard renderer
│   │   └── notify.py            # Optional Telegram/Discord/Email daily digest
│   └── main.py                  # CLI (--mode prelim | eod | sync-meta | backfill)
├── tests/
│   ├── test_breadth.py          # Unit tests for 4% counts, 10d ratio, ATR ext
│   └── test_industry.py         # Unit tests for lift, z-score, fixed-cohort Δlift, pace
└── .github/workflows/
    └── daily_monitor.yml        # Mon-Fri runs at 16:20 ET & 20:30 ET + Sunday sync
```

### Build Phases & Validation Checklist

1. **Phase 1 — Metadata & Ingestion (`sync-meta` + `backfill`):**
   - Implement `massive_ref.py` + `edgar_client.py` to build `tickers.parquet` (active US `CS` and `ADRC` tickers with 4-digit `sic_code` mapped to ~46 industries, targeting `< 3%` unclassified).
   - Implement `alpaca_client.py` with rate-limited batching (100 tickers/request, `feed=sip`, `adjustment=split`) and `fred_client.py` (`SP500`).
   - Run a fast 120-trading-day backfill first to validate all 5 report sections in minutes; then optionally run a background backfill back to 2016 to populate full 10-year Momentum Leader % percentile bands.
2. **Phase 2 — Core Analytics & Unit Tests:**
   - Implement `features.py`, `breadth.py`, and `industry.py`.
   - Verify mathematically on synthetic fixtures:
     - `lift` weighted average across all industries equals `1.00`.
     - Fixed-cohort `Δlift` excludes IPOs listed within the last 21 trading days.
     - `z-score` excludes industries with `base < 20` and flags `|z| > 1.96`.
3. **Phase 3 — Visual Report & Dashboard:**
   - Build all 5 visual modules: (1) KPI cards + 2-month color-coded Daily Breadth Table, (2) 4% Momentum Pulse diverging bar chart with `±300` reference lines, (3) 6-month Momentum Leader % line chart with shaded percentile bands, (4) 3-tier Industry Level Table with inline lift bars, and (5) Top Strengthening / Weakening Industry Rotation Tables with `r(Δlift, pace)`.
4. **Phase 4 — Automation & Health Guards:**
   - Configure GitHub Actions with `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `MASSIVE_API_KEY`, `FRED_API_KEY`, and `SEC_USER_AGENT` secrets.
   - Add pre-publish assertions: `len(U_breadth) > 1500` and valid `SPY`/`QQQ` bars for target date so holiday or partial data never overwrites a good report.

---

## 5. What Insights You Gain & How to Read the Monitor

Combining market-wide breadth with industry-level statistics answers three sequential questions every trading day: **"Is the wind at my back?"**, **"Where are we in the cycle?"**, and **"Where is leadership rotating?"**

### 5.1 Market Health & Short-Term Timing (Sections 1 & 2)

- **4% Momentum Pulse (`UP 4%` vs `DN 4%`):** Captures institutional participation. Days with `UP 4% >= 300` signal breadth thrusts and emerging rallies; days with `DN 4% >= 300` (such as `749` on Nov 20, 2026) signal heavy distribution or liquidation.
- **10-Day Ratio:** Smooths single-day noise. Readings **below 1.0** confirm sellers control short-term momentum; a sharp flip from `< 1.0` back above `1.5–2.0` often marks a tradable swing low.
- **`% > 20D` & `% > 50D`:** Exposes index-level illusions (e.g., `SPY`/`QQQ` rising while `% > 50D` falls = narrow mega-cap leadership). Extremes (`% > 20D <= 10%` or `% > 50D <= 20%`) mark oversold washout zones.
- **`SPY / QQQ` ATR Distance from 50d EMA:** Acts as a "rubber band" gauge. Readings beyond **+5 ATR** warn of overextension; readings near **-4 to -5 ATR** (e.g., SPY `-4.09`, QQQ `-4.25` on Nov 20, 2026) signal stretched downside with elevated snap-back risk.

### 5.2 Cycle Positioning (Section 3)

- **Momentum Leader % (`動力股佔比`) vs. Historical Percentiles:**
  - **Extreme Washout ($\le 4.1\%$, 5th percentile):** Breakout failure rates are high; defensive/cash posture favored while watching for a turn.
  - **Healthy Uptrend ($15\%\text{–}31\%$):** Broad trend participation; breakouts and pullbacks tend to follow through.
  - **Overheated / Euphoria ($\ge 39.4\%$, 95th percentile):** Late-stage expansion; tighten trailing stops.

### 5.3 Industry Leadership & Rotation Playbook (Sections 4 & 5)

| Signal Pattern | `lift` & `z` | `Quarterly Median` | `Δlift` (Relative Share) | `pace` (Absolute Speed) | Interpretation & Actionable Insight |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **True Broad Leader** | High (`z > 1.96`) | Strongly Positive | Positive | Positive | Healthy, broad-based leadership accelerating in both relative and absolute terms. |
| **Narrow-Breadth Trap** | High (`z > 1.96`) | **Negative** | Mixed | Negative | Only a few outlier stocks surged $\ge 20\%$ while the typical stock is down (e.g., *Biotech & Pharma*: lift `1.64x`, quarterly median `-17.0%`). High stock-selection risk. |
| **Defensive / "Falling Less" Illusion** | High | Flat or Mildly Negative | **Strongly Positive** | **Negative** | Gained share only because the rest of the market crashed harder (e.g., *Health Care Services*: `Δlift +3.52`, `21d median -2.7%`, `pace -3.1%`). Shows defensive resilience, not an active uptrend. |
| **Fading Former Leader** | Moderate to High | Positive or Fading | **Strongly Negative** | **Strongly Negative** | Carried by old gains from 8–10 weeks ago, but actively rolling over (e.g., *Crypto & Specialty Finance*: lift `2.36x -> 0.73x`, `Δlift -1.62`, `pace -12.5%`). |
| **Early Bottoming Turnaround** | Low (`~0x–0.5x`) | Deeply Negative | Flat / Near Zero | **Positive** | Invisible on static level tables, but the typical stock is accelerating off lows (e.g., *Construction*: lift `0.00x`, quarterly median `-18.3%`, `pace +3.2%`). Early watchlist candidate. |

### 5.4 Built-In Statistical Caveats

- **Multiple-Testing Noise:** Testing ~38 industries at $z > 1.96$ (5%) expects ~1.9 false positives by chance on any single day—look for multi-day persistence.
- **Look-Ahead Bias in `Δlift`:** Fixed-cohort `Δlift` is ideal for live rotation tracking, but do not backtest it as a historical signal without point-in-time constituent lists.
- **Low `r(Δlift, pace)` Warning:** When correlation is low (e.g., `0.24`), relative share shifts and absolute price speed are diverging—always read both columns together.

---

## 6. Ready-to-Paste Kickoff Prompt for Your Coding Agent

Copy and paste the following prompt along with `market_monitor_implementation_plan.md` into your coding agent:

> Please implement the US Stock Market Breadth & Industry Momentum Monitor specified in `market_monitor_implementation_plan.md` using the **$0/month free API stack**:
> - **Daily OHLCV bars (US stocks + SPY/QQQ):** Alpaca Market Data API (Free Basic plan, `GET /v2/stocks/bars`, `feed=sip`, `adjustment=split`, batched 100 tickers/request with a 200 req/min rate limiter)
> - **Ticker universe (`CS`/`ADRC` filter):** Massive.com Stocks Basic (Free, `GET /v3/reference/tickers`, 5 req/min, weekly sync)
> - **Industry (`SIC`) mapping:** SEC EDGAR (`company_tickers.json` + submissions JSON at 10 req/sec with `User-Agent` header) mapped via `config/sic_industry_map.csv`
> - **S&P 500 index close:** FRED `SP500` API
> - **Storage & Output:** Local DuckDB + partitioned Parquet files, rendering a self-contained static HTML dashboard (all 5 sections + conditional formatting) with a GitHub Actions workflow running Mon–Fri at 16:20 ET (prelim) and 20:30 ET (EOD).
>
> Please start by scaffolding the repository, writing unit tests for `breadth.py` and `industry.py` (verifying `lift`, binomial `z-score`, fixed-cohort `Δlift`, and `pace`), and building the ingestion + 120-day fast backfill pipeline before implementing the HTML dashboard renderer.
