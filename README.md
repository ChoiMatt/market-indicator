# US Stock Market Breadth & Industry Momentum Monitor ($0/mo Free Stack)

Automated, near-zero-delay US equity market breadth and industry momentum monitor modeled after the **Kelileo CUP Market Monitor**, built on a **$0/month free API stack** with DuckDB + Hive-partitioned Parquet storage and static GitHub Pages deployment.

## Free Data Stack

| Role | Provider | Cost | Notes |
| :--- | :--- | :--- | :--- |
| **Daily OHLCV Bars (US Stocks + SPY/QQQ)** | Alpaca Market Data (Free Basic) | $0/mo | `GET /v2/stocks/bars` with `feed=delayed_sip` (clamped `end <= now - 16m`), 100 tickers/call, 180–200 req/min |
| **US Common Stock + ADR Universe (`CS`/`ADRC`)** | Massive.com Stocks Basic | $0/mo | Weekly `GET /v3/reference/tickers` (separate `type=CS` and `type=ADRC` passes, major US exchanges only, 5 req/min) |
| **4-Digit SIC Industry Codes** | SEC EDGAR API | $0/mo | Keyless `company_tickers.json` + cached `submissions/CIK{cik}.json` (`<= 8 req/sec`) mapped via `config/sic_industry_map.csv` |
| **Official S&P 500 Close** | FRED (`SP500`) | $0/mo | Authenticated JSON API with automatic keyless public CSV fallback + SPY proxy on 16:20 ET prelim runs |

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

Open `site/index.html` in your browser to inspect all 5 sections (Daily Breadth Table, 4% Momentum Pulse, Momentum Leader % with percentile bands, 3-tier Industry Level Table with BH-FDR & persistence streaks, and Industry Rotation `Δlift` vs `pace` scatter + tables).

### 3. Live Production Setup

1. Copy `.env.example` to `.env` and populate your free keys (`ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `MASSIVE_API_KEY`, `SEC_USER_AGENT`, optional `FRED_API_KEY`).
2. Run initial weekly metadata sync + fast 120-trading-day bootstrap:

```bash
python -m src.main --mode sync-meta
python -m src.main --mode backfill --days 120
```

3. Optional full 10-year backfill for empirical Momentum Leader % percentile bands:

```bash
python -m src.main --mode backfill --start-date 2016-01-01 --include-raw-filters
```

4. Daily operations (automated via `.github/workflows/daily_monitor.yml`):

```bash
python -m src.main --mode prelim            # 16:20 ET fast post-close run
python -m src.main --mode eod --notify      # 21:30 ET final EOD reconciliation (post-FRED)
python -m src.main --mode reconcile-splits  # Weekly 150-day split consistency refresh
python -m src.main --mode render            # Re-render HTML locally without API calls
```

## Run Tests

```bash
pytest
```

## GitHub Actions & GitHub Pages Deployment

1. Push this repository to GitHub and enable **Settings → Pages → Source: GitHub Actions**.
2. Add repository Secrets: `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `MASSIVE_API_KEY`, `SEC_USER_AGENT`, and optionally `FRED_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_WEBHOOK_URL`.
3. Trigger **Actions → US Market Breadth & Industry Momentum Monitor → Run workflow** with `mode=sync-meta`, then `mode=backfill` (`backfill_days=120`).
4. Daily state persists automatically in a prerelease asset (`data-snapshot`) so your Parquet database survives ephemeral runners with zero git history bloat.
