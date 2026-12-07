"""Alpaca Market Data API (Free Basic: delayed_sip / 200 req/min) daily OHLCV client."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Iterable, Sequence
from typing import Any

import httpx
import polars as pl

from config.settings import Settings
from src.ingest.calendar_utils import ET_TZ, UTC_TZ, latest_trading_day, session_close_utc
from src.ingest.rate_limit import TokenBucketRateLimiter, request_with_retry
from src.ingest.sic_mapper import normalize_ticker_canonical

logger = logging.getLogger(__name__)

BENCHMARK_ETFS = ("SPY", "QQQ")

BARS_SCHEMA = {
    "symbol": pl.Utf8,
    "date": pl.Date,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "vwap": pl.Float64,
    "trade_count": pl.Int64,
    "raw_close": pl.Float64,
    "raw_volume": pl.Float64,
}


def _chunked(items: Sequence[str], size: int) -> Iterable[list[str]]:
    for idx in range(0, len(items), size):
        yield list(items[idx : idx + size])


def _year_chunks(start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date]]:
    """Split a multi-year date range into calendar-year slices for clean backfill pagination."""
    chunks: list[tuple[dt.date, dt.date]] = []
    year = start.year
    while year <= end.year:
        chunk_start = max(start, dt.date(year, 1, 1))
        chunk_end = min(end, dt.date(year, 12, 31))
        chunks.append((chunk_start, chunk_end))
        year += 1
    return chunks


class AlpacaBarsClient:
    """Batched, rate-limited client for Alpaca `GET /v2/stocks/bars`."""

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
            settings.alpaca_rate_limit_per_min,
            burst=10.0,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> AlpacaBarsClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        if not self._settings.alpaca_api_key or not self._settings.alpaca_secret_key:
            raise ValueError(
                "ALPACA_API_KEY and ALPACA_SECRET_KEY are required for Alpaca bar ingestion."
            )
        return {
            "APCA-API-KEY-ID": self._settings.alpaca_api_key,
            "APCA-API-SECRET-KEY": self._settings.alpaca_secret_key,
        }

    def _safe_end_iso(
        self,
        end_date: dt.date,
        *,
        feed: str,
        now_utc: dt.datetime | None = None,
    ) -> str:
        """Compute RFC3339 `end` timestamp safe for Alpaca Free Basic `feed=sip`.

        On Free Basic accounts, `/v2/stocks/bars` with `timeframe=1Day&feed=sip`
        rejects queries touching an in-progress trading day (before close + 15m)
        or timestamps within the last 15 minutes with `403 Forbidden`.
        """
        effective_date = end_date
        current = (now_utc or dt.datetime.now(UTC_TZ)).astimezone(UTC_TZ)
        if feed == "sip":
            today_et = current.astimezone(ET_TZ).date()
            if effective_date >= today_et:
                settled_utc = session_close_utc(today_et) + dt.timedelta(minutes=16)
                if current < settled_utc:
                    prev_closed = latest_trading_day(now_utc=current, require_sip_settled=True)
                    logger.warning(
                        "Requested SIP daily bars through %s before NYSE close+16m (%s UTC); "
                        "clamping end date to last settled session %s.",
                        effective_date,
                        settled_utc.strftime("%H:%M"),
                        prev_closed,
                    )
                    effective_date = prev_closed

        requested_end = dt.datetime(
            effective_date.year, effective_date.month, effective_date.day, 23, 59, 59, tzinfo=UTC_TZ
        )
        if feed == "sip":
            safe_cutoff = current - dt.timedelta(minutes=16)
            effective_end = min(requested_end, safe_cutoff)
        else:
            effective_end = requested_end
        return effective_end.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _fetch_batch(
        self,
        symbols: list[str],
        start_date: dt.date,
        end_date: dt.date,
        *,
        adjustment: str = "split",
        feed: str | None = None,
        now_utc: dt.datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch daily bars for one symbol batch, exhausting `next_page_token`."""
        effective_feed = feed or self._settings.alpaca_feed
        url = f"{self._settings.alpaca_data_base_url.rstrip('/')}/v2/stocks/bars"
        start_iso = f"{start_date.isoformat()}T00:00:00Z"
        end_iso = self._safe_end_iso(end_date, feed=effective_feed, now_utc=now_utc)

        if start_iso > end_iso:
            logger.info(
                "Skipping batch because start=%s is after safe delayed cutoff end=%s.",
                start_iso,
                end_iso,
            )
            return []

        records: list[dict[str, Any]] = []
        page_token: str | None = None

        while True:
            params: dict[str, Any] = {
                "symbols": ",".join(symbols),
                "timeframe": "1Day",
                "start": start_iso,
                "end": end_iso,
                "feed": effective_feed,
                "adjustment": adjustment,
                "limit": 10000,
                "sort": "asc",
            }
            if page_token is not None:
                params["page_token"] = page_token

            try:
                resp = request_with_retry(
                    self._client,
                    "GET",
                    url,
                    headers=self._headers(),
                    params=params,
                    limiter=self._limiter,
                )
            except httpx.HTTPStatusError as exc:
                logger.error(
                    "Alpaca HTTP %s for feed=%s (%s..%s): %s",
                    exc.response.status_code,
                    effective_feed,
                    start_iso,
                    end_iso,
                    exc.response.text[:300],
                )
                raise
            payload = resp.json()
            bars_by_symbol: dict[str, list[dict[str, Any]]] = payload.get("bars") or {}

            for sym, bar_list in bars_by_symbol.items():
                canonical = normalize_ticker_canonical(sym)
                for bar in bar_list:
                    ts_str = str(bar["t"])
                    bar_date = dt.date.fromisoformat(ts_str[:10])
                    close_val = float(bar["c"])
                    vol_val = float(bar["v"])
                    records.append(
                        {
                            "symbol": canonical,
                            "date": bar_date,
                            "open": float(bar["o"]),
                            "high": float(bar["h"]),
                            "low": float(bar["l"]),
                            "close": close_val,
                            "volume": vol_val,
                            "vwap": float(bar["vw"]) if bar.get("vw") is not None else None,
                            "trade_count": int(bar["n"]) if bar.get("n") is not None else None,
                        }
                    )

            page_token = payload.get("next_page_token")
            if not page_token:
                break

        return records

    def fetch_daily_bars(
        self,
        symbols: Sequence[str],
        start_date: dt.date,
        end_date: dt.date,
        *,
        include_benchmarks: bool = True,
        include_raw_filters: bool = False,
        batch_size: int | None = None,
        feed: str | None = None,
        now_utc: dt.datetime | None = None,
    ) -> pl.DataFrame:
        """Fetch split-adjusted daily bars (and optional raw close/volume for exact filters)."""
        unique_syms = sorted(
            {normalize_ticker_canonical(s) for s in symbols if s and s.strip()}
            | (set(BENCHMARK_ETFS) if include_benchmarks else set())
        )
        if not unique_syms:
            return pl.DataFrame(schema=BARS_SCHEMA)

        span_days = (end_date - start_date).days
        effective_batch_size = batch_size or (
            self._settings.alpaca_batch_size_daily
            if span_days <= 45
            else self._settings.alpaca_batch_size_backfill
        )
        date_windows = (
            [(start_date, end_date)]
            if span_days <= 370
            else _year_chunks(start_date, end_date)
        )

        split_rows: list[dict[str, Any]] = []
        raw_rows: list[dict[str, Any]] = []

        for w_start, w_end in date_windows:
            for batch in _chunked(unique_syms, effective_batch_size):
                split_rows.extend(
                    self._fetch_batch(
                        batch,
                        w_start,
                        w_end,
                        adjustment="split",
                        feed=feed,
                        now_utc=now_utc,
                    )
                )
                if include_raw_filters:
                    raw_rows.extend(
                        self._fetch_batch(
                            batch,
                            w_start,
                            w_end,
                            adjustment="raw",
                            feed=feed,
                            now_utc=now_utc,
                        )
                    )

        if not split_rows:
            return pl.DataFrame(schema=BARS_SCHEMA)

        split_df = pl.DataFrame(
            split_rows,
            schema={k: v for k, v in BARS_SCHEMA.items() if k not in ("raw_close", "raw_volume")},
        ).unique(subset=["symbol", "date"], keep="last")

        if include_raw_filters and raw_rows:
            raw_df = (
                pl.DataFrame(
                    [
                        {
                            "symbol": r["symbol"],
                            "date": r["date"],
                            "raw_close": r["close"],
                            "raw_volume": r["volume"],
                        }
                        for r in raw_rows
                    ],
                    schema={
                        "symbol": pl.Utf8,
                        "date": pl.Date,
                        "raw_close": pl.Float64,
                        "raw_volume": pl.Float64,
                    },
                )
                .unique(subset=["symbol", "date"], keep="last")
            )
            merged = split_df.join(raw_df, on=["symbol", "date"], how="left")
            merged = merged.with_columns(
                pl.coalesce([pl.col("raw_close"), pl.col("close")]).alias("raw_close"),
                pl.coalesce([pl.col("raw_volume"), pl.col("volume")]).alias("raw_volume"),
            )
        else:
            merged = split_df.with_columns(
                pl.col("close").alias("raw_close"),
                pl.col("volume").alias("raw_volume"),
            )

        return merged.select(list(BARS_SCHEMA.keys())).sort(["symbol", "date"])

    def fetch_recent_split_symbols(
        self,
        start_date: dt.date,
        end_date: dt.date,
    ) -> list[str]:
        """Fetch symbols with forward/reverse splits in `[start_date, end_date]` via Alpaca API.

        Returns an empty list gracefully if the endpoint is unavailable on the user's tier,
        in which case callers fall back to rolling-window split reconciliation.
        """
        url = f"{self._settings.alpaca_data_base_url.rstrip('/')}/v1/corporate-actions"
        params: dict[str, Any] = {
            "types": "forward_split,reverse_split",
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
            "limit": 1000,
        }
        symbols: set[str] = set()
        page_token: str | None = None
        try:
            while True:
                if page_token:
                    params["page_token"] = page_token
                resp = request_with_retry(
                    self._client,
                    "GET",
                    url,
                    headers=self._headers(),
                    params=params,
                    limiter=self._limiter,
                )
                payload = resp.json()
                actions = payload.get("corporate_actions") or {}
                for split_kind in ("forward_splits", "reverse_splits"):
                    for item in actions.get(split_kind) or []:
                        sym = item.get("symbol")
                        if sym:
                            symbols.add(normalize_ticker_canonical(str(sym)))
                page_token = payload.get("next_page_token")
                if not page_token:
                    break
        except httpx.HTTPError as exc:
            logger.warning(
                "Alpaca corporate-actions split lookup unavailable (%s); "
                "falling back to rolling-window split reconciliation.",
                exc,
            )
            return []
        return sorted(symbols)
