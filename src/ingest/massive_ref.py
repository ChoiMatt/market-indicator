"""Massive.com (formerly Polygon.io) Free Stocks Basic reference ticker client."""

from __future__ import annotations

import logging
from typing import Any

import httpx
import polars as pl

from config.settings import Settings
from src.ingest.rate_limit import TokenBucketRateLimiter, request_with_retry
from src.ingest.sic_mapper import normalize_ticker_canonical

logger = logging.getLogger(__name__)


class MassiveReferenceClient:
    """Client for Massive.com `/v3/reference/tickers` (Free Basic: 5 req/min).

    Important API rule: `/v3/reference/tickers` accepts a single `type=` parameter,
    so we run two clean paginated passes (`type=CS` and `type=ADRC`) and filter to
    major US exchanges (`XNYS`, `XNAS`, `XASE`, `ARCX`, `BATS`) to exclude OTC names
    that are absent from consolidated SIP equity bars.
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
        self._limiter = limiter or TokenBucketRateLimiter.per_minute(
            settings.massive_rate_limit_per_min,
            burst=1.0,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> MassiveReferenceClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        if not self._settings.massive_api_key:
            raise ValueError("MASSIVE_API_KEY is required for Massive.com reference sync.")
        return {"Authorization": f"Bearer {self._settings.massive_api_key}"}

    def fetch_tickers_by_type(
        self,
        security_type: str,
        *,
        active: bool = True,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Paginate through `/v3/reference/tickers` for a single security type (`CS` or `ADRC`)."""
        base_url = f"{self._settings.massive_base_url.rstrip('/')}/v3/reference/tickers"
        params: dict[str, Any] = {
            "market": "stocks",
            "locale": "us",
            "type": security_type,
            "active": "true" if active else "false",
            "limit": limit,
            "sort": "ticker",
            "order": "asc",
        }
        rows: list[dict[str, Any]] = []
        next_url: str | None = base_url
        page = 0

        while next_url is not None:
            page += 1
            request_params = params if page == 1 else None
            resp = request_with_retry(
                self._client,
                "GET",
                next_url,
                headers=self._headers(),
                params=request_params,
                limiter=self._limiter,
            )
            payload = resp.json()
            results = payload.get("results") or []
            rows.extend(results)
            next_url = payload.get("next_url")
            logger.info(
                "Massive tickers type=%s active=%s page=%d fetched=%d total=%d",
                security_type,
                active,
                page,
                len(results),
                len(rows),
            )
        return rows

    def fetch_us_equity_universe(
        self,
        *,
        include_delisted: bool = False,
        major_exchanges_only: bool = True,
    ) -> pl.DataFrame:
        """Fetch active US Common Stocks (`CS`) and ADRs (`ADRC`) as a clean Polars DataFrame."""
        raw_rows: list[dict[str, Any]] = []
        for sec_type in ("CS", "ADRC"):
            raw_rows.extend(self.fetch_tickers_by_type(sec_type, active=True))
            if include_delisted:
                raw_rows.extend(self.fetch_tickers_by_type(sec_type, active=False))

        allowed_exchanges = set(self._settings.major_us_exchanges)
        normalized: list[dict[str, Any]] = []
        seen: set[str] = set()

        for item in raw_rows:
            raw_ticker = str(item.get("ticker") or "").strip()
            if not raw_ticker:
                continue
            symbol = normalize_ticker_canonical(raw_ticker)
            if symbol in seen:
                continue

            exchange = str(item.get("primary_exchange") or "").strip().upper()
            if major_exchanges_only and exchange and exchange not in allowed_exchanges:
                continue
            if major_exchanges_only and not exchange:
                continue

            cik_raw = item.get("cik")
            cik = str(cik_raw).strip().zfill(10) if cik_raw and str(cik_raw).strip().isdigit() else None

            seen.add(symbol)
            normalized.append(
                {
                    "symbol": symbol,
                    "name": str(item.get("name") or "").strip(),
                    "type": str(item.get("type") or "").strip().upper(),
                    "primary_exchange": exchange,
                    "cik": cik,
                    "active": bool(item.get("active", True)),
                }
            )

        schema = {
            "symbol": pl.Utf8,
            "name": pl.Utf8,
            "type": pl.Utf8,
            "primary_exchange": pl.Utf8,
            "cik": pl.Utf8,
            "active": pl.Boolean,
        }
        if not normalized:
            return pl.DataFrame(schema=schema)
        return pl.DataFrame(normalized, schema=schema).sort("symbol")

    def fetch_ticker_sic_fallback(self, symbol: str) -> tuple[str | None, str | None]:
        """Optional single-ticker lookup on `/v3/reference/tickers/{ticker}` for missing SIC codes."""
        url = f"{self._settings.massive_base_url.rstrip('/')}/v3/reference/tickers/{symbol}"
        try:
            resp = request_with_retry(
                self._client,
                "GET",
                url,
                headers=self._headers(),
                limiter=self._limiter,
            )
            results = resp.json().get("results") or {}
            sic = results.get("sic_code")
            desc = results.get("sic_description")
            return (str(sic).zfill(4) if sic else None, str(desc) if desc else None)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None, None
            raise
