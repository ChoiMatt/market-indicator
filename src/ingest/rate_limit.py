"""Token-bucket rate limiter and resilient HTTP retry helpers."""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class TokenBucketRateLimiter:
    """Thread-safe token-bucket rate limiter."""

    def __init__(
        self,
        rate_per_second: float,
        capacity: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second must be positive")
        self._rate = float(rate_per_second)
        self._capacity = float(capacity if capacity is not None else max(1.0, rate_per_second))
        self._tokens = self._capacity
        self._clock = clock
        self._sleeper = sleeper
        self._last_refill = self._clock()
        self._lock = threading.Lock()

    @classmethod
    def per_minute(
        cls,
        requests_per_minute: float,
        burst: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> TokenBucketRateLimiter:
        rate_per_sec = requests_per_minute / 60.0
        cap = burst if burst is not None else min(max(1.0, requests_per_minute / 10.0), 10.0)
        return cls(rate_per_second=rate_per_sec, capacity=cap, clock=clock, sleeper=sleeper)

    def acquire(self, tokens: float = 1.0) -> None:
        """Block until `tokens` are available."""
        while True:
            with self._lock:
                now = self._clock()
                elapsed = max(0.0, now - self._last_refill)
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                self._last_refill = now
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                wait_seconds = (tokens - self._tokens) / self._rate
            self._sleeper(wait_seconds)


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    limiter: TokenBucketRateLimiter | None = None,
    max_retries: int = 4,
    base_backoff: float = 1.0,
    sleeper: Callable[[float], None] = time.sleep,
    **kwargs: Any,
) -> httpx.Response:
    """Execute an HTTP request with rate limiting and exponential backoff on transient failures."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        if limiter is not None:
            limiter.acquire()
        try:
            response = client.request(method, url, **kwargs)
            if response.status_code not in RETRYABLE_STATUS_CODES:
                response.raise_for_status()
                return response

            if attempt == max_retries:
                response.raise_for_status()

            retry_after_hdr = response.headers.get("Retry-After")
            if retry_after_hdr and retry_after_hdr.replace(".", "", 1).isdigit():
                delay = float(retry_after_hdr)
            else:
                delay = base_backoff * (2**attempt) + random.uniform(0.0, 0.4)
            logger.warning(
                "HTTP %s from %s (attempt %d/%d); retrying in %.2fs",
                response.status_code,
                url,
                attempt + 1,
                max_retries + 1,
                delay,
            )
            sleeper(delay)
        except httpx.HTTPStatusError:
            raise
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt == max_retries:
                raise
            delay = base_backoff * (2**attempt) + random.uniform(0.0, 0.4)
            logger.warning(
                "Network error calling %s (%s, attempt %d/%d); retrying in %.2fs",
                url,
                exc,
                attempt + 1,
                max_retries + 1,
                delay,
            )
            sleeper(delay)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Unreachable retry exit for {url}")
