"""Keyless 3-tier S&P 500 close fetcher: yfinance (^GSPC) + keyless FRED CSV + SPY proxy."""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging
from collections.abc import Callable

import httpx
import polars as pl

from config.settings import Settings
from src.ingest.rate_limit import TokenBucketRateLimiter, request_with_retry

logger = logging.getLogger(__name__)

SP500_SCHEMA = {
    "date": pl.Date,
    "close": pl.Float64,
    "source": pl.Utf8,
}


def _default_yfinance_fetch(start_date: dt.date, end_date: dt.date) -> pl.DataFrame:
    """Fetch single-ticker `^GSPC` via `yfinance` (with optional `curl_cffi` impersonation)."""
    import yfinance as yf  # type: ignore[import-untyped]

    kwargs: dict[str, object] = {}
    try:
        from curl_cffi import requests as cffi_requests  # type: ignore[import-untyped]

        kwargs["session"] = cffi_requests.Session(impersonate="chrome")
    except Exception:
        pass

    ticker = yf.Ticker("^GSPC", **kwargs)
    # yfinance `end` is exclusive, so add 2 days to ensure `end_date` is captured
    hist = ticker.history(
        start=start_date.isoformat(),
        end=(end_date + dt.timedelta(days=2)).isoformat(),
        interval="1d",
        auto_adjust=False,
    )
    if hist is None or hist.empty:
        return pl.DataFrame(schema=SP500_SCHEMA)

    rows: list[dict[str, object]] = []
    for ts, row in hist.iterrows():
        close_val = row.get("Close")
        if close_val is None or close_val != close_val:  # skip NaN
            continue
        obs_date = ts.date() if hasattr(ts, "date") else dt.date.fromisoformat(str(ts)[:10])
        if start_date <= obs_date <= end_date:
            rows.append(
                {
                    "date": obs_date,
                    "close": float(close_val),
                    "source": "yfinance_gspc",
                }
            )
    if not rows:
        return pl.DataFrame(schema=SP500_SCHEMA)
    return pl.DataFrame(rows, schema=SP500_SCHEMA).unique(subset=["date"], keep="last").sort("date")


class Sp500Client:
    """Keyless S&P 500 daily close client resilient to GitHub Actions Yahoo 429 blocks.

    Cascade:
    1. Keyless FRED public CSV (`fredgraph.csv?id=SP500`) — authoritative, zero API keys,
       never blocks datacenter IPs (publishes ~21:00 ET).
    2. Single-ticker `yfinance` (`^GSPC`) — fills same-day 16:20 ET close before FRED publishes;
       gracefully caught & skipped if Yahoo rate-limits the CI runner IP.
    3. If neither has today's bar yet at 16:20 ET, `breadth.py` automatically estimates
       today's close via `SPY` daily return (marked `sp500_is_proxy = True`).
    """

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        limiter: TokenBucketRateLimiter | None = None,
        yfinance_fetcher: Callable[[dt.date, dt.date], pl.DataFrame] | None = None,
    ) -> None:
        self._settings = settings
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=30.0)
        self._limiter = limiter or TokenBucketRateLimiter(rate_per_second=2.0, capacity=2.0)
        self._yf_fetch = yfinance_fetcher or _default_yfinance_fetch

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Sp500Client:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def fetch_fred_csv(self, start_date: dt.date, end_date: dt.date) -> pl.DataFrame:
        """Fetch official S&P 500 closes from FRED's keyless public CSV endpoint."""
        url = (
            f"{self._settings.fred_csv_url}"
            f"&cosd={start_date.isoformat()}&coed={end_date.isoformat()}"
        )
        resp = request_with_retry(self._client, "GET", url, limiter=self._limiter)
        rows: list[dict[str, object]] = []
        reader = csv.DictReader(io.StringIO(resp.text))
        for rec in reader:
            date_val = (rec.get("observation_date") or rec.get("DATE") or "").strip()
            price_val = (rec.get("SP500") or "").strip()
            if not date_val or not price_val or price_val == ".":
                continue
            obs_date = dt.date.fromisoformat(date_val[:10])
            if start_date <= obs_date <= end_date:
                rows.append(
                    {
                        "date": obs_date,
                        "close": float(price_val),
                        "source": "fred_csv",
                    }
                )
        if not rows:
            return pl.DataFrame(schema=SP500_SCHEMA)
        return pl.DataFrame(rows, schema=SP500_SCHEMA).unique(subset=["date"], keep="last").sort("date")

    def fetch_sp500(
        self,
        start_date: dt.date,
        end_date: dt.date | None = None,
        *,
        use_yfinance: bool = True,
        use_fred_csv: bool = True,
    ) -> pl.DataFrame:
        """Fetch merged S&P 500 daily closes (FRED CSV authoritative + yfinance same-day fill)."""
        effective_end = end_date or dt.date.today()
        frames: list[pl.DataFrame] = []

        if use_yfinance:
            try:
                yf_df = self._yf_fetch(start_date, effective_end)
                if not yf_df.is_empty():
                    frames.append(yf_df.select(list(SP500_SCHEMA.keys())))
                    logger.info("Fetched %d ^GSPC observations via yfinance.", yf_df.height)
            except Exception as exc:
                logger.warning(
                    "yfinance ^GSPC fetch failed (%s); continuing with keyless FRED CSV / SPY fallback.",
                    exc,
                )

        if use_fred_csv:
            try:
                fred_df = self.fetch_fred_csv(start_date, effective_end)
                if not fred_df.is_empty():
                    frames.append(fred_df.select(list(SP500_SCHEMA.keys())))
                    logger.info("Fetched %d SP500 observations via keyless FRED CSV.", fred_df.height)
            except Exception as exc:
                logger.warning("Keyless FRED CSV fetch failed (%s).", exc)

        if not frames:
            return pl.DataFrame(schema=SP500_SCHEMA)

        # Concat with FRED CSV appended last so `keep="last"` prefers official FRED prints
        # while retaining yfinance ^GSPC for any same-day bar not yet published on FRED.
        return (
            pl.concat(frames, how="vertical")
            .unique(subset=["date"], keep="last")
            .sort("date")
        )
