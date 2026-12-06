"""FRED (St. Louis Fed) S&P 500 daily close client (API + keyless CSV fallback)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import logging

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


class FredSp500Client:
    """Fetches official daily S&P 500 closes from FRED series `SP500`.

    Uses the authenticated FRED JSON API when `FRED_API_KEY` is configured, and
    automatically falls back to FRED's public keyless CSV endpoint when omitted.
    """

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        limiter: TokenBucketRateLimiter | None = None,
    ) -> None:
        self._settings = settings
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=30.0)
        self._limiter = limiter or TokenBucketRateLimiter(rate_per_second=2.0, capacity=2.0)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> FredSp500Client:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _fetch_via_api(self, start_date: dt.date, end_date: dt.date) -> pl.DataFrame:
        url = f"{self._settings.fred_base_url.rstrip('/')}/series/observations"
        params = {
            "series_id": "SP500",
            "api_key": self._settings.fred_api_key,
            "file_type": "json",
            "observation_start": start_date.isoformat(),
            "observation_end": end_date.isoformat(),
        }
        resp = request_with_retry(
            self._client,
            "GET",
            url,
            params=params,
            limiter=self._limiter,
        )
        observations = resp.json().get("observations") or []
        rows: list[dict[str, object]] = []
        for obs in observations:
            val_str = str(obs.get("value") or "").strip()
            if not val_str or val_str == ".":
                continue
            rows.append(
                {
                    "date": dt.date.fromisoformat(str(obs["date"])[:10]),
                    "close": float(val_str),
                    "source": "fred_api",
                }
            )
        if not rows:
            return pl.DataFrame(schema=SP500_SCHEMA)
        return pl.DataFrame(rows, schema=SP500_SCHEMA).unique(subset=["date"], keep="last").sort("date")

    def _fetch_via_csv(self, start_date: dt.date, end_date: dt.date) -> pl.DataFrame:
        url = (
            f"{self._settings.fred_csv_url}"
            f"&cosd={start_date.isoformat()}&coed={end_date.isoformat()}"
        )
        resp = request_with_retry(
            self._client,
            "GET",
            url,
            limiter=self._limiter,
        )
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
    ) -> pl.DataFrame:
        """Fetch FRED `SP500` closes in `[start_date, end_date]`."""
        effective_end = end_date or dt.date.today()
        if self._settings.fred_api_key:
            try:
                return self._fetch_via_api(start_date, effective_end)
            except httpx.HTTPError as exc:
                logger.warning("FRED JSON API failed (%s); falling back to public CSV.", exc)
        return self._fetch_via_csv(start_date, effective_end)
