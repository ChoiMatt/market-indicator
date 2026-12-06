# US Stock Market Breadth & Industry Momentum Monitor ($0/mo, 1-API-Key Stack)

Automated, near-zero-delay US equity market breadth and industry momentum monitor modeled after the **Kelileo CUP Market Monitor**. Runs for **$0/month** with **only 1 free API key (Alpaca)** plus keyless public exchange/government endpoints, DuckDB + Hive-partitioned Parquet storage, GitHub Releases persistence, and static GitHub Pages deployment.

## Streamlined $0/Month (1-API-Key) Data Stack

| Role | Provider | Auth / Cost | Implementation Details |
| :--- | :--- | :--- | :--- |
| **Daily OHLCV Bars (US Stocks + SPY/QQQ)** | Alpaca Market Data (Free Basic) | **1 Free API Key** ($0/mo) | `GET /v2/stocks/bars` (`feed=sip` with `end <= now_utc - 16m` clamping & automatic `delayed_sip` 403 fallback, `adjustment=split`, 100 tickers/call, 180 req/min) |
| **Active US Ticker Universe (No ETFs)** | Nasdaq Trader Symbol Directory | **Keyless** ($0/mo) | Official daily `nasdaqlisted.txt` + `otherlisted.txt`; filters ETFs, test issues, warrants, units, rights, preferreds, baby bonds, ETNs, and closed-end funds while preserving REITs & ADRs |
| **4-Digit SIC Industry Codes** | SEC EDGAR API | **Keyless** ($0/mo; `User-Agent` email header) | `company_tickers.json` + incrementally cached `submissions/CIK{cik}.json` (`<= 8 req/sec`) mapped via `config/sic_industry_map.csv` + `config/ticker_industry_overrides.csv` |
| **S&P 500 Index Close** | `yfinance` (`^GSPC`) + Keyless FRED CSV + `SPY` proxy | **Keyless** ($0/mo) | Resilient 3-tier cascade: fast same-day `^GSPC` print when unblocked, authoritative keyless FRED CSV (`fredgraph.csv?id=SP500`) for CI reliability, and automatic `SPY` return proxy at 16:20 ET if needed |

## Quick Start

### 1. Install (Python 3.11+)

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

### 2. Zero-Key Instant Demo (Preview All 5 Dashboard Sections Immediately)

```bash
python -m src.main --mode demo
```

Open `site/index.html` in your browser to inspect all 5 sections (Daily Breadth Table, 4% Momentum Pulse, Momentum Leader % with 10-year reference percentile bands, 3-tier Industry Level Table with BH-FDR & persistence streaks, and Industry Rotation `Δlift` vs `pace` scatter + tables).

### 3. Live Production Setup (Only 1 Free API Key!)

1. Copy `.env.example` to `.env` and fill in your free **Alpaca** paper-trading keys (`ALPACA_API_KEY`, `ALPACA_SECRET_KEY`) and your `SEC_USER_AGENT` email string.
2. Run initial bootstrap (syncs Nasdaq Trader + SEC EDGAR + 200 trading days of bars for a complete Day-1 6-month chart, zero 10-year survivorship bias):

```bash
python -m src.main --mode bootstrap
```

3. Daily & weekly operations (automated via `.github/workflows/daily_monitor.yml`):

```bash
python -m src.main --mode prelim          # 16:20 ET fast post-close run
python -m src.main --mode eod --notify    # 21:30 ET final EOD reconciliation (post-FRED CSV)
python -m src.main --mode weekly-refresh  # Sunday Nasdaq/EDGAR sync + 140d split-adjusted refresh
python -m src.main --mode render          # Re-render HTML locally without API calls
```

## Run Tests

```bash
pytest
```

## GitHub Actions & GitHub Pages Deployment

1. Push this repository to GitHub and enable **Settings → Pages → Source: GitHub Actions**.
2. Add repository Secrets: `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `SEC_USER_AGENT` (plus optional `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_WEBHOOK_URL`).
3. Trigger **Actions → US Market Breadth & Industry Momentum Monitor → Run workflow** with `mode=bootstrap`.
4. Daily Parquet state + append-only `daily_breadth.csv` persist automatically in a prerelease GitHub Release asset (`data-latest`) with zero Git history bloat.
