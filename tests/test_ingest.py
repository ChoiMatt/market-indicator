"""Unit tests for SIC mapper, mocked API clients (Alpaca, Massive, EDGAR, FRED), storage, and calendar."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import polars as pl

from config.settings import PROJECT_ROOT, Settings
from src.ingest.alpaca_client import AlpacaBarsClient
from src.ingest.calendar_utils import is_trading_day, is_within_et_window
from src.ingest.edgar_client import SecEdgarClient
from src.ingest.fred_client import FredSp500Client
from src.ingest.massive_ref import MassiveReferenceClient
from src.ingest.rate_limit import TokenBucketRateLimiter
from src.ingest.sic_mapper import (
    SicIndustryMapper,
    edgar_ticker_candidates,
    normalize_ticker_canonical,
)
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
    # Broad fallbacks keep unclassified minimal
    assert mapper.lookup("3640")[0] == "Electrical Equipment & Power"
    assert mapper.lookup("2899")[0] == "Chemicals & Specialty Materials"
    assert mapper.lookup(None) == ("Unclassified", "Unclassified")

    assert normalize_ticker_canonical("brk/b") == "BRK.B"
    assert "BRK-B" in edgar_ticker_candidates("BRK.B")


def test_massive_reference_separate_type_passes_and_otc_filter() -> None:
    seen_types: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sec_type = request.url.params.get("type", "")
        seen_types.append(sec_type)
        if sec_type == "CS":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"ticker": "AAPL", "name": "Apple Inc.", "type": "CS", "primary_exchange": "XNAS", "cik": "0000320193", "active": True},
                        {"ticker": "OTC1", "name": "Pink Sheet Co", "type": "CS", "primary_exchange": "OTCM", "cik": None, "active": True},
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "results": [
                    {"ticker": "TSM", "name": "TSMC ADR", "type": "ADRC", "primary_exchange": "XNYS", "cik": "0001046179", "active": True},
                ]
            },
        )

    settings = Settings(massive_api_key="test-key")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    with MassiveReferenceClient(settings, http_client=client, limiter=_fast_limiter()) as mclient:
        df = mclient.fetch_us_equity_universe()

    assert seen_types == ["CS", "ADRC"]
    assert df["symbol"].to_list() == ["AAPL", "TSM"]  # OTC1 excluded


def test_edgar_client_ticker_normalization_and_cache(tmp_path: Path) -> None:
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
            "symbol": ["AAPL", "BRK.B"],
            "name": ["Apple", "Berkshire"],
            "type": ["CS", "CS"],
            "primary_exchange": ["XNAS", "XNYS"],
            "cik": ["0000320193", None],  # BRK.B must resolve via BRK-B variant in EDGAR
            "active": [True, True],
        }
    )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with SecEdgarClient(settings, http_client=client, limiter=_fast_limiter()) as eclient:
        enriched_1 = eclient.enrich_tickers_with_sic(tickers, mapper, cache_path=settings.cik_sic_cache_path)
        assert len(submission_calls) == 2
        # Second run must hit cache -> ZERO new submission HTTP calls
        enriched_2 = eclient.enrich_tickers_with_sic(tickers, mapper, cache_path=settings.cik_sic_cache_path)
        assert len(submission_calls) == 2

    rows = {r["symbol"]: r for r in enriched_2.to_dicts()}
    assert rows["BRK.B"]["cik"] == "0001067983"
    assert rows["BRK.B"]["industry"] == "Insurance"
    assert rows["AAPL"]["industry"] == "Computer & Hardware"
    assert enriched_1.height == 2


def test_alpaca_client_delayed_sip_clamping_and_pagination() -> None:
    captured_params: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        captured_params.append(params)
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

    settings = Settings(alpaca_api_key="k", alpaca_secret_key="s", alpaca_feed="delayed_sip")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    now_utc = dt.datetime(2026, 11, 20, 21, 20, 0, tzinfo=dt.timezone.utc)  # 16:20 EST

    with AlpacaBarsClient(settings, http_client=client, limiter=_fast_limiter()) as aclient:
        df = aclient.fetch_daily_bars(
            ["AAPL"],
            dt.date(2026, 11, 20),
            dt.date(2026, 11, 20),
            include_benchmarks=True,
            now_utc=now_utc,
        )

    assert len(captured_params) == 2
    assert captured_params[0]["feed"] == "delayed_sip"
    assert captured_params[0]["adjustment"] == "split"
    # End timestamp must be clamped to <= 21:04:00Z (now - 16 min)
    assert captured_params[0]["end"] == "2026-11-20T21:04:00Z"
    assert set(df["symbol"].to_list()) == {"AAPL", "SPY"}


def test_fred_client_api_and_csv_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "observations" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "observations": [
                        {"date": "2026-11-19", "value": "5900.25"},
                        {"date": "2026-11-20", "value": "."},
                        {"date": "2026-11-21", "value": "5925.50"},
                    ]
                },
            )
        return httpx.Response(
            200,
            text="observation_date,SP500\n2026-11-19,5900.25\n2026-11-20,.\n2026-11-21,5925.50\n",
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with FredSp500Client(Settings(fred_api_key="abc"), http_client=client, limiter=_fast_limiter()) as f_api:
        df_api = f_api.fetch_sp500(dt.date(2026, 11, 19), dt.date(2026, 11, 21))
    assert df_api["close"].to_list() == [5900.25, 5925.5]
    assert df_api["source"].to_list() == ["fred_api", "fred_api"]

    with FredSp500Client(Settings(fred_api_key=""), http_client=client, limiter=_fast_limiter()) as f_csv:
        df_csv = f_csv.fetch_sp500(dt.date(2026, 11, 19), dt.date(2026, 11, 21))
    assert df_csv["close"].to_list() == [5900.25, 5925.5]
    assert df_csv["source"].to_list() == ["fred_csv", "fred_csv"]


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

    # Overwrite 2026-01-02 close via upsert -> no duplicate row
    df2 = df1.filter(pl.col("date") == dt.date(2026, 1, 2)).with_columns(pl.lit(206.5).alias("close"))
    upsert_bars_partitioned(df2, bars_dir)

    queried = query_bars_duckdb(bars_dir, start_date=dt.date(2025, 12, 1), end_date=dt.date(2026, 1, 31))
    assert queried.height == 2
    assert queried.filter(pl.col("date") == dt.date(2026, 1, 2))["close"].to_list() == [206.5]


def test_calendar_holidays_and_dst_schedule_window() -> None:
    # Christmas 2026 is a Friday (NYSE closed); Dec 24 is a Thursday (NYSE open)
    assert is_trading_day(dt.date(2026, 12, 25)) is False
    assert is_trading_day(dt.date(2026, 12, 24)) is True

    et = ZoneInfo("America/New_York")
    assert is_within_et_window(16, 20, current_et=dt.datetime(2026, 11, 20, 16, 25, tzinfo=et)) is True
    assert is_within_et_window(16, 20, current_et=dt.datetime(2026, 11, 20, 15, 20, tzinfo=et)) is False
    assert is_within_et_window(21, 30, current_et=dt.datetime(2026, 11, 20, 21, 32, tzinfo=et)) is True
