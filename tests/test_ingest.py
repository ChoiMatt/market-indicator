"""Unit tests for SIC mapper, Nasdaq Trader directory, EDGAR + overrides, Alpaca, SP500 cascade, storage, and calendar."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import polars as pl

from config.settings import PROJECT_ROOT, Settings
from src.ingest.alpaca_client import AlpacaBarsClient
from src.ingest.calendar_utils import (
    is_in_et_time_range,
    is_trading_day,
    is_within_et_window,
    latest_trading_day,
)
from src.main import _should_skip_scheduled_run
from src.ingest.edgar_client import SecEdgarClient
from src.ingest.nasdaq_dir import NasdaqDirectoryClient
from src.ingest.rate_limit import TokenBucketRateLimiter
from src.ingest.sic_mapper import (
    SicIndustryMapper,
    edgar_ticker_candidates,
    normalize_ticker_canonical,
)
from src.ingest.sp500_client import SP500_SCHEMA, Sp500Client
from src.ingest.storage import query_bars_duckdb, upsert_bars_partitioned


def _fast_limiter() -> TokenBucketRateLimiter:
    return TokenBucketRateLimiter(rate_per_second=1_000_000.0, capacity=1_000_000.0)


def test_sic_mapper_precedence_and_coverage() -> None:
    mapper = SicIndustryMapper.from_csv(PROJECT_ROOT / "config" / "sic_industry_map.csv")
    assert len(mapper.industries) >= 40
    # Priority-1 exact overrides must beat broader ranges
    assert mapper.lookup("3674")[0] == "Semiconductors"
    assert mapper.lookup("7372")[0] == "Software & Cloud"
    assert mapper.lookup("2836")[0] == "Biotech & Pharma"
    assert mapper.lookup("6798")[0] == "REITs & Real Estate"
    assert mapper.lookup("6199")[0] == "Crypto & Specialty Finance"
    assert mapper.lookup("8062")[0] == "Health Care Services"
    assert mapper.lookup("1520")[0] == "Construction & Engineering"
    assert mapper.lookup("5810")[0] == "Restaurants & Food Service"
    assert mapper.lookup("4100")[0] == "Railroads & Trucking"
    # Broad fallbacks keep unclassified minimal
    assert mapper.lookup("3640")[0] == "Electrical Equipment & Power"
    assert mapper.lookup("2899")[0] == "Chemicals & Specialty Materials"
    assert mapper.lookup(None) == ("Unclassified", "Unclassified")

    assert normalize_ticker_canonical("brk/b") == "BRK.B"
    assert "BRK-B" in edgar_ticker_candidates("BRK.B")


def test_nasdaq_directory_filtering_cqs_symbols_cefs_reits_and_adrs() -> None:
    nasdaq_txt = "\n".join(
        [
            "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares",
            "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N",
            "GOOGL|Alphabet Inc. - Class A Common Stock|Q|N|N|100|N|N",
            "QQQ|Invesco QQQ Trust, Series 1|G|N|N|100|Y|N",
            "SPACW|Example Acquisition Corp. - Warrant|S|N|N|100|N|N",
            "TESTX|Nasdaq Test Issue|Q|Y|N|100|N|N",
            "ASML|ASML Holding N.V. - New York Registry Shares|Q|N|N|100|N|N",
            "File Creation Time: 1207202606:00|||||||",
        ]
    )
    other_txt = "\n".join(
        [
            "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol",
            "BRK B|Berkshire Hathaway Inc. Class B Common Stock|N|BRK.B|N|100|N|BRK-B",
            "O|Realty Income Corporation Real Estate Investment Trust Common Stock|N|O|N|100|N|O",
            "FBRT|Franklin BSP Realty Trust, Inc. Common Stock|N|FBRT|N|100|N|FBRT",
            "BLK|BlackRock, Inc. Common Stock|N|BLK|N|100|N|BLK",
            "BXSL|Blackstone Secured Lending Fund Common Shares of Beneficial Interest|N|BXSL|N|100|N|BXSL",
            "TSM|Taiwan Semiconductor Manufacturing Company Ltd. American Depositary Shares|N|TSM|N|100|N|TSM",
            "BAC$P|Bank of America Corporation Depositary Shares Preferred Series P|N|BACpP|N|100|N|BAC-P",
            "PTY|PIMCO Corporate & Income Opportunity Fund|N|PTY|N|100|N|PTY",
            "GOF|Guggenheim Strategic Opportunities Fund Common Shares of Beneficial Interest|N|GOF|N|100|N|GOF",
            "BST|BlackRock Science and Technology Trust Common Shares of Beneficial Interest|N|BST|N|100|N|BST",
            "MQY|Blackrock MuniYield Quality Fund, Inc. Common Stock|N|MQY|N|100|N|MQY",
            "TBB|AT&T Inc. 5.35% Global Notes due 2066|N|TBB|N|100|N|TBB",
            "SPY|SPDR S&P 500 ETF Trust|P|SPY|Y|100|N|SPY",
            "XYZ+|Example Corp Warrants|N|XYZ.WS|N|100|N|XYZ+",
            "File Creation Time: 1207202606:00|||||||",
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("nasdaqlisted.txt"):
            return httpx.Response(200, text=nasdaq_txt)
        return httpx.Response(200, text=other_txt)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with NasdaqDirectoryClient(Settings(), http_client=client, limiter=_fast_limiter()) as nclient:
        df = nclient.fetch_us_equity_universe()

    rows = {r["symbol"]: r for r in df.to_dicts()}
    # Valid common stocks, REITs (O, FBRT), asset managers (BLK), BDCs (BXSL), and ADRs pass; CEFs (PTY, GOF, BST, MQY) dropped
    assert set(rows.keys()) == {"AAPL", "ASML", "BLK", "BRK.B", "BXSL", "FBRT", "GOOGL", "O", "TSM"}
    assert rows["TSM"]["type"] == "ADRC"
    assert rows["ASML"]["type"] == "ADRC"
    assert rows["BRK.B"]["primary_exchange"] == "XNYS"
    assert rows["O"]["type"] == "CS"


def test_edgar_client_ticker_normalization_cache_and_overrides(tmp_path: Path) -> None:
    submission_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert "User-Agent" in request.headers and "@" in request.headers["User-Agent"]
        if request.url.path.endswith("company_tickers.json"):
            return httpx.Response(
                200,
                json={
                    "0": {"cik_str": 1067983, "ticker": "BRK-B", "title": "BERKSHIRE HATHAWAY INC"},
                    "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
                },
            )
        submission_calls.append(request.url.path)
        if "0001067983" in request.url.path:
            return httpx.Response(200, json={"sic": "6331", "sicDescription": "Fire, Marine & Casualty Insurance", "name": "BERKSHIRE"})
        return httpx.Response(200, json={"sic": "3571", "sicDescription": "Electronic Computers", "name": "Apple Inc."})

    settings = Settings(sec_user_agent="TestMonitor qa@example.com", data_dir=tmp_path)
    mapper = SicIndustryMapper.from_csv(PROJECT_ROOT / "config" / "sic_industry_map.csv")
    tickers = pl.DataFrame(
        {
            "symbol": ["AAPL", "BRK.B", "TSM"],
            "name": ["Apple", "Berkshire", "TSMC ADR"],
            "type": ["CS", "CS", "ADRC"],
            "primary_exchange": ["XNAS", "XNYS", "XNYS"],
            "cik": ["0000320193", None, None],  # BRK.B via BRK-B in EDGAR; TSM via ticker_industry_overrides.csv
            "active": [True, True, True],
        }
    )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with SecEdgarClient(settings, http_client=client, limiter=_fast_limiter()) as eclient:
        enriched_1 = eclient.enrich_tickers_with_sic(
            tickers,
            mapper,
            cache_path=settings.cik_sic_cache_path,
            overrides_path=PROJECT_ROOT / "config" / "ticker_industry_overrides.csv",
            use_default_seed=False,
        )
        assert len(submission_calls) == 2
        # Second run must hit cache -> ZERO new submission HTTP calls
        enriched_2 = eclient.enrich_tickers_with_sic(
            tickers,
            mapper,
            cache_path=settings.cik_sic_cache_path,
            overrides_path=PROJECT_ROOT / "config" / "ticker_industry_overrides.csv",
            use_default_seed=False,
        )
        assert len(submission_calls) == 2

    rows = {r["symbol"]: r for r in enriched_2.to_dicts()}
    assert rows["BRK.B"]["cik"] == "0001067983"
    assert rows["BRK.B"]["industry"] == "Insurance"
    assert rows["AAPL"]["industry"] == "Computer & Hardware"
    assert rows["TSM"]["industry"] == "Semiconductors"
    assert enriched_1.height == 3


def test_edgar_client_survives_403_using_bundled_seed_and_overrides(tmp_path: Path) -> None:
    def blocked_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="Forbidden")

    settings = Settings(sec_user_agent="TestMonitor qa@domain.org", data_dir=tmp_path)
    mapper = SicIndustryMapper.from_csv(PROJECT_ROOT / "config" / "sic_industry_map.csv")
    tickers = pl.DataFrame(
        {
            "symbol": ["AAPL", "BRK.B", "SBUX", "TSM", "BRANDNEWIPO"],
            "name": ["Apple", "Berkshire", "Starbucks", "TSMC ADR", "Brand New IPO Corp"],
            "type": ["CS", "CS", "CS", "ADRC", "CS"],
            "primary_exchange": ["XNAS", "XNYS", "XNAS", "XNYS", "XNAS"],
            "cik": [None, None, None, None, None],
            "active": [True, True, True, True, True],
        }
    )

    client = httpx.Client(transport=httpx.MockTransport(blocked_handler))
    with SecEdgarClient(settings, http_client=client, limiter=_fast_limiter()) as eclient:
        enriched = eclient.enrich_tickers_with_sic(
            tickers,
            mapper,
            cache_path=settings.cik_sic_cache_path,
            overrides_path=PROJECT_ROOT / "config" / "ticker_industry_overrides.csv",
            seed_path=PROJECT_ROOT / "config" / "sec_sic_seed.csv.gz",
        )

    rows = {r["symbol"]: r for r in enriched.to_dicts()}
    assert rows["AAPL"]["industry"] == "Computer & Hardware"
    assert rows["BRK.B"]["industry"] == "Insurance"
    assert rows["SBUX"]["industry"] == "Restaurants & Food Service"
    assert rows["TSM"]["industry"] == "Semiconductors"
    assert rows["BRANDNEWIPO"]["industry"] == "Unclassified"
    # Bundled seed should also initialize local cache cleanly for subsequent runs
    assert settings.cik_sic_cache_path.exists()


def test_alpaca_client_end_clamping_intraday_safety_and_pagination() -> None:
    captured_params: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        captured_params.append(params)
        assert params.get("feed") == "sip"
        if params.get("page_token") is None:
            return httpx.Response(
                200,
                json={
                    "bars": {
                        "AAPL": [{"t": "2026-11-20T05:00:00Z", "o": 220.0, "h": 225.0, "l": 219.0, "c": 224.0, "v": 45000000, "vw": 222.5, "n": 310000}]
                    },
                    "next_page_token": "PAGE2",
                },
            )
        return httpx.Response(
            200,
            json={
                "bars": {
                    "SPY": [{"t": "2026-11-20T05:00:00Z", "o": 580.0, "h": 584.0, "l": 579.0, "c": 583.0, "v": 65000000, "vw": 581.5, "n": 400000}]
                },
                "next_page_token": None,
            },
        )

    settings = Settings(alpaca_api_key="k", alpaca_secret_key="s", alpaca_feed="sip")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    # Case 1: Post-close at 16:20 EST (21:20 UTC) -> end clamped to 21:04:00Z (now - 16 min)
    post_close_utc = dt.datetime(2026, 11, 20, 21, 20, 0, tzinfo=dt.timezone.utc)
    with AlpacaBarsClient(settings, http_client=client, limiter=_fast_limiter()) as aclient:
        df = aclient.fetch_daily_bars(
            ["AAPL"],
            dt.date(2026, 11, 20),
            dt.date(2026, 11, 20),
            include_benchmarks=True,
            now_utc=post_close_utc,
        )

    assert len(captured_params) == 2
    assert captured_params[0]["feed"] == "sip"
    assert captured_params[0]["adjustment"] == "split"
    assert captured_params[0]["end"] == "2026-11-20T21:04:00Z"
    assert set(df["symbol"].to_list()) == {"AAPL", "SPY"}

    # Case 2: Intraday Monday 2026-12-07 at 10:04 EST (15:04 UTC) -> clamps end back to Friday 2026-12-04
    captured_params.clear()
    intraday_utc = dt.datetime(2026, 12, 7, 15, 4, 0, tzinfo=dt.timezone.utc)
    with AlpacaBarsClient(settings, http_client=client, limiter=_fast_limiter()) as aclient:
        aclient.fetch_daily_bars(
            ["AAPL"],
            dt.date(2026, 12, 1),
            dt.date(2026, 12, 7),
            include_benchmarks=False,
            now_utc=intraday_utc,
        )
    assert captured_params[0]["end"] == "2026-12-04T23:59:59Z"


def test_sp500_cascade_merges_yfinance_same_day_with_authoritative_fred_csv() -> None:
    def fred_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text="observation_date,SP500\n2026-11-19,5900.25\n2026-11-20,.\n2026-11-21,5925.50\n",
        )

    def mock_yf(start: dt.date, end: dt.date) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "date": [dt.date(2026, 11, 21), dt.date(2026, 11, 24)],
                "close": [5925.48, 5960.10],  # 11-21 overridden by official FRED; 11-24 kept as fresh same-day
                "source": ["yfinance_gspc", "yfinance_gspc"],
            },
            schema=SP500_SCHEMA,
        )

    client = httpx.Client(transport=httpx.MockTransport(fred_handler))
    with Sp500Client(Settings(), http_client=client, limiter=_fast_limiter(), yfinance_fetcher=mock_yf) as sp:
        df = sp.fetch_sp500(dt.date(2026, 11, 19), dt.date(2026, 11, 24))

    rows = {r["date"]: (r["close"], r["source"]) for r in df.to_dicts()}
    assert rows[dt.date(2026, 11, 19)] == (5900.25, "fred_csv")
    assert rows[dt.date(2026, 11, 21)] == (5925.50, "fred_csv")  # FRED preferred over yfinance
    assert rows[dt.date(2026, 11, 24)] == (5960.10, "yfinance_gspc")  # Same-day preserved

    # Simulate Yahoo 429 block in GitHub Actions -> must seamlessly fall back to keyless FRED CSV
    def blocked_yf(start: dt.date, end: dt.date) -> pl.DataFrame:
        raise RuntimeError("429 Too Many Requests")

    with Sp500Client(Settings(), http_client=client, limiter=_fast_limiter(), yfinance_fetcher=blocked_yf) as sp2:
        df2 = sp2.fetch_sp500(dt.date(2026, 11, 19), dt.date(2026, 11, 24))
    assert df2["close"].to_list() == [5900.25, 5925.50]


def test_partitioned_parquet_upsert_and_duckdb_query(tmp_path: Path) -> None:
    bars_dir = tmp_path / "bars"
    df1 = pl.DataFrame(
        {
            "symbol": ["AAPL", "AAPL"],
            "date": [dt.date(2025, 12, 31), dt.date(2026, 1, 2)],
            "open": [200.0, 202.0],
            "high": [203.0, 205.0],
            "low": [199.0, 201.0],
            "close": [201.0, 204.0],
            "volume": [10_000_000.0, 12_000_000.0],
            "vwap": [201.0, 203.0],
            "trade_count": [100_000, 110_000],
            "raw_close": [201.0, 204.0],
            "raw_volume": [10_000_000.0, 12_000_000.0],
        }
    )
    upsert_bars_partitioned(df1, bars_dir)
    assert (bars_dir / "year=2025" / "bars.parquet").exists()
    assert (bars_dir / "year=2026" / "bars.parquet").exists()

    df2 = df1.filter(pl.col("date") == dt.date(2026, 1, 2)).with_columns(pl.lit(206.5).alias("close"))
    upsert_bars_partitioned(df2, bars_dir)

    queried = query_bars_duckdb(bars_dir, start_date=dt.date(2025, 12, 1), end_date=dt.date(2026, 1, 31))
    assert queried.height == 2
    assert queried.filter(pl.col("date") == dt.date(2026, 1, 2))["close"].to_list() == [206.5]


def test_calendar_holidays_and_dst_schedule_window(tmp_path: Path) -> None:
    assert is_trading_day(dt.date(2026, 12, 25)) is False
    assert is_trading_day(dt.date(2026, 12, 24)) is True

    # Before NYSE close + 16m on Monday 2026-12-07 -> steps back to Friday 2026-12-04
    assert latest_trading_day(now_utc=dt.datetime(2026, 12, 7, 15, 4, tzinfo=dt.timezone.utc)) == dt.date(2026, 12, 4)
    # After NYSE close + 16m on Monday 2026-12-07 (21:20 UTC = 16:20 EST) -> returns 2026-12-07
    assert latest_trading_day(now_utc=dt.datetime(2026, 12, 7, 21, 20, tzinfo=dt.timezone.utc)) == dt.date(2026, 12, 7)

    et = ZoneInfo("America/New_York")
    assert is_within_et_window(16, 20, current_et=dt.datetime(2026, 11, 20, 16, 25, tzinfo=et)) is True
    assert is_within_et_window(16, 20, current_et=dt.datetime(2026, 11, 20, 15, 20, tzinfo=et)) is False
    assert is_within_et_window(21, 30, current_et=dt.datetime(2026, 11, 20, 21, 32, tzinfo=et)) is True
    assert is_in_et_time_range(16, 18, 17, 15, current_et=dt.datetime(2026, 11, 20, 16, 18, tzinfo=et)) is True
    assert is_in_et_time_range(16, 18, 17, 15, current_et=dt.datetime(2026, 11, 20, 17, 16, tzinfo=et)) is False

    # State-based idempotent schedule guard tests
    settings = Settings(data_dir=tmp_path / "data", site_dir=tmp_path / "site")

    def _write_summary(d: dt.date, *, is_prelim: bool, is_proxy: bool = False) -> None:
        rdir = settings.reports_dir / d.isoformat()
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "summary.json").write_text(
            json.dumps({"date": d.isoformat(), "is_prelim": is_prelim, "market": {"sp500_is_proxy": is_proxy}}),
            encoding="utf-8",
        )

    # Prior trading day 2026-12-08 is already published as final EOD
    _write_summary(dt.date(2026, 12, 8), is_prelim=False, is_proxy=False)

    # 1. Off-DST early prelim (15:25 EST on Dec 9) resolves to Dec 8 (already published) -> SKIP
    assert _should_skip_scheduled_run("prelim", settings=settings, current_et=dt.datetime(2026, 12, 9, 15, 25, tzinfo=et))[0] is True
    # 2. On-time prelim (16:19 EST on Dec 9) -> Dec 9 not published -> RUN
    assert _should_skip_scheduled_run("prelim", settings=settings, current_et=dt.datetime(2026, 12, 9, 16, 19, tzinfo=et))[0] is False
    # 3. 8-hour-delayed prelim (00:30 EST next morning Dec 10, still before Dec 10 close) -> RUN!
    assert _should_skip_scheduled_run("prelim", settings=settings, current_et=dt.datetime(2026, 12, 10, 5, 26, tzinfo=et))[0] is False

    # Mark Dec 9 prelim published (with SPY proxy)
    _write_summary(dt.date(2026, 12, 9), is_prelim=True, is_proxy=True)
    # 4. Duplicate prelim cron -> SKIP
    assert _should_skip_scheduled_run("prelim", settings=settings, current_et=dt.datetime(2026, 12, 9, 17, 25, tzinfo=et))[0] is True
    # 5. Off-DST early EOD (20:37 EST on Dec 9, before 21:15 ET FRED window) -> SKIP
    assert _should_skip_scheduled_run("eod", settings=settings, current_et=dt.datetime(2026, 12, 9, 20, 37, tzinfo=et))[0] is True
    # 6. On-time EOD (21:37 EST on Dec 9) -> RUN to upgrade prelim to final EOD
    assert _should_skip_scheduled_run("eod", settings=settings, current_et=dt.datetime(2026, 12, 9, 21, 37, tzinfo=et))[0] is False
    # 7. 8-hour-delayed EOD (05:26 EST next morning Dec 10, matching real GitHub Actions backlog!) -> RUN!
    assert _should_skip_scheduled_run("eod", settings=settings, current_et=dt.datetime(2026, 12, 10, 5, 26, tzinfo=et))[0] is False

    # Mark Dec 9 final EOD published with official FRED close
    _write_summary(dt.date(2026, 12, 9), is_prelim=False, is_proxy=False)
    # 8. Duplicate EOD cron (even next morning) -> SKIP cleanly
    assert _should_skip_scheduled_run("eod", settings=settings, current_et=dt.datetime(2026, 12, 10, 5, 57, tzinfo=et))[0] is True

    # 9. Christmas Day 2026 (NYSE closed): Dec 24 already published -> BOTH prelim and eod SKIP
    _write_summary(dt.date(2026, 12, 24), is_prelim=False, is_proxy=False)
    assert _should_skip_scheduled_run("prelim", settings=settings, current_et=dt.datetime(2026, 12, 25, 16, 25, tzinfo=et))[0] is True
    assert _should_skip_scheduled_run("eod", settings=settings, current_et=dt.datetime(2026, 12, 25, 21, 37, tzinfo=et))[0] is True
