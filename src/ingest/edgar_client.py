"""SEC EDGAR free keyless CIK -> 4-digit SIC client with persistent local caching."""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import logging
from pathlib import Path
from typing import Any

import httpx
import polars as pl

from config.settings import Settings
from src.ingest.rate_limit import TokenBucketRateLimiter, request_with_retry
from src.ingest.sic_mapper import (
    SicIndustryMapper,
    edgar_ticker_candidates,
    normalize_ticker_canonical,
)

logger = logging.getLogger(__name__)

SEC_COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL_TEMPLATE = "https://data.sec.gov/submissions/CIK{cik}.json"

CACHE_SCHEMA = {
    "cik": pl.Utf8,
    "sic_code": pl.Utf8,
    "sic_description": pl.Utf8,
    "entity_name": pl.Utf8,
    "fetched_at": pl.Utf8,
}


class SecEdgarClient:
    """Fetches CIK mappings and 4-digit SIC codes from SEC EDGAR (<= 10 req/sec)."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        limiter: TokenBucketRateLimiter | None = None,
    ) -> None:
        self._settings = settings
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=30.0)
        self._limiter = limiter or TokenBucketRateLimiter(
            rate_per_second=settings.sec_rate_limit_per_sec,
            capacity=min(4.0, settings.sec_rate_limit_per_sec),
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> SecEdgarClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        ua = self._settings.sec_user_agent.strip()
        if not ua or "@" not in ua:
            raise ValueError(
                "SEC_USER_AGENT must contain an app name and contact email "
                "(e.g., 'USMarketMonitor you@domain.com')."
            )
        if "example.com" in ua.lower():
            logger.warning(
                "SEC_USER_AGENT contains 'example.com'; SEC EDGAR may return 403 Forbidden. "
                "Set SEC_USER_AGENT to a real contact email."
            )
        return {
            "User-Agent": ua,
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
        }

    def fetch_company_tickers(self) -> dict[str, str]:
        """Return mapping from uppercase ticker variants -> 10-digit zero-padded CIK."""
        resp = request_with_retry(
            self._client,
            "GET",
            SEC_COMPANY_TICKERS_URL,
            headers=self._headers(),
            limiter=self._limiter,
        )
        raw: dict[str, dict[str, Any]] = resp.json()
        mapping: dict[str, str] = {}
        for entry in raw.values():
            ticker = str(entry.get("ticker") or "").strip().upper()
            cik_str = str(entry.get("cik_str") or "").strip()
            if not ticker or not cik_str.isdigit():
                continue
            cik = cik_str.zfill(10)
            canonical = normalize_ticker_canonical(ticker)
            mapping[ticker] = cik
            mapping[canonical] = cik
            for variant in edgar_ticker_candidates(canonical):
                mapping.setdefault(variant, cik)
        logger.info("Loaded %d ticker->CIK keys from SEC EDGAR.", len(mapping))
        return mapping

    def fetch_cik_sic(self, cik: str) -> dict[str, str | None]:
        """Fetch 4-digit SIC code & description from `data.sec.gov/submissions/CIK{cik}.json`."""
        cik_padded = str(cik).strip().zfill(10)
        url = SEC_SUBMISSIONS_URL_TEMPLATE.format(cik=cik_padded)
        try:
            resp = request_with_retry(
                self._client,
                "GET",
                url,
                headers=self._headers(),
                limiter=self._limiter,
            )
            payload = resp.json()
            sic_raw = str(payload.get("sic") or "").strip()
            sic_code = sic_raw.zfill(4) if sic_raw.isdigit() else None
            return {
                "cik": cik_padded,
                "sic_code": sic_code,
                "sic_description": str(payload.get("sicDescription") or "").strip() or None,
                "entity_name": str(payload.get("name") or "").strip() or None,
                "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            }
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return {
                    "cik": cik_padded,
                    "sic_code": None,
                    "sic_description": None,
                    "entity_name": None,
                    "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                }
            raise

    @staticmethod
    def load_cache(cache_path: Path) -> pl.DataFrame:
        if cache_path.exists():
            return pl.read_parquet(cache_path)
        return pl.DataFrame(schema=CACHE_SCHEMA)

    @staticmethod
    def save_cache(df: pl.DataFrame, cache_path: Path) -> None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(".parquet.tmp")
        df.unique(subset=["cik"], keep="last").sort("cik").write_parquet(tmp_path)
        tmp_path.replace(cache_path)

    @staticmethod
    def load_ticker_overrides(overrides_path: Path | None) -> dict[str, tuple[str, str]]:
        """Load manual `symbol -> (industry, sector)` patches from CSV."""
        if overrides_path is None or not overrides_path.exists():
            return {}
        overrides: dict[str, tuple[str, str]] = {}
        with overrides_path.open("r", encoding="utf-8", newline="") as fh:
            filtered_lines = [
                line for line in fh if line.strip() and not line.lstrip().startswith("#")
            ]
        reader = csv.DictReader(filtered_lines)
        for row in reader:
            sym = normalize_ticker_canonical(row["symbol"])
            overrides[sym] = (row["industry"].strip(), row["sector"].strip())
        return overrides

    @staticmethod
    def load_sic_seed(
        seed_path: Path | None,
    ) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
        """Load bundled public SEC ticker->CIK and CIK->SIC seed table (`sec_sic_seed.csv.gz`)."""
        if seed_path is None or not seed_path.exists():
            return {}, {}

        ticker_to_cik: dict[str, str] = {}
        cik_to_sic: dict[str, dict[str, Any]] = {}
        opener = gzip.open if seed_path.suffix == ".gz" else open
        with opener(seed_path, "rt", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                sym = normalize_ticker_canonical(row.get("symbol") or "")
                cik_raw = (row.get("cik") or "").strip()
                sic_raw = (row.get("sic_code") or "").strip()
                sic_desc = (row.get("sic_description") or "").strip() or None
                cik = cik_raw.zfill(10) if cik_raw.isdigit() else None
                sic_code = sic_raw.zfill(4) if sic_raw.isdigit() else None

                if sym and cik:
                    ticker_to_cik[sym] = cik
                    for variant in edgar_ticker_candidates(sym):
                        ticker_to_cik.setdefault(variant, cik)
                if cik and cik not in cik_to_sic:
                    cik_to_sic[cik] = {
                        "cik": cik,
                        "sic_code": sic_code,
                        "sic_description": sic_desc,
                        "entity_name": None,
                        "fetched_at": "seed",
                    }
        return ticker_to_cik, cik_to_sic

    def enrich_tickers_with_sic(
        self,
        tickers_df: pl.DataFrame,
        mapper: SicIndustryMapper,
        *,
        cache_path: Path | None = None,
        overrides_path: Path | None = None,
        seed_path: Path | None = None,
        use_default_seed: bool = True,
        checkpoint_every: int = 200,
    ) -> pl.DataFrame:
        """Populate `cik`, `sic_code`, `sic_description`, `industry`, and `sector`.

        Uses the bundled public SEC seed (`config/sec_sic_seed.csv.gz`) + local cache first,
        then queries live SEC EDGAR only for unmapped/new tickers. If SEC EDGAR returns
        403 Forbidden (common on GitHub Actions Azure IP ranges), degrades gracefully using
        seeded/cached SIC codes and `ticker_industry_overrides.csv`.
        """
        effective_cache_path = cache_path or self._settings.cik_sic_cache_path
        effective_overrides_path = (
            overrides_path if overrides_path is not None else self._settings.ticker_overrides_path
        )
        effective_seed_path = (
            seed_path
            if seed_path is not None
            else (self._settings.sec_sic_seed_path if use_default_seed else None)
        )

        overrides = self.load_ticker_overrides(effective_overrides_path)
        seed_ticker_to_cik, seed_cik_map = self.load_sic_seed(effective_seed_path)

        cache_df = self.load_cache(effective_cache_path)
        cached_map: dict[str, dict[str, Any]] = dict(seed_cik_map)
        for row in cache_df.to_dicts():
            cached_map[row["cik"]] = row

        rows = tickers_df.to_dicts()

        # Step 1a: Fill missing CIKs from bundled seed first (zero network calls)
        for row in rows:
            if not row.get("cik"):
                for cand in edgar_ticker_candidates(row["symbol"]):
                    if cand in seed_ticker_to_cik:
                        row["cik"] = seed_ticker_to_cik[cand]
                        break

        # Step 1b: Only call SEC company_tickers.json if some non-overridden tickers still lack CIK
        need_cik_lookup = any(
            not row.get("cik") and normalize_ticker_canonical(row["symbol"]) not in overrides
            for row in rows
        )
        sec_blocked = False
        if need_cik_lookup:
            try:
                edgar_ticker_to_cik = self.fetch_company_tickers()
                for row in rows:
                    if not row.get("cik"):
                        for cand in edgar_ticker_candidates(row["symbol"]):
                            if cand in edgar_ticker_to_cik:
                                row["cik"] = edgar_ticker_to_cik[cand]
                                break
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 403:
                    sec_blocked = True
                    logger.warning(
                        "SEC EDGAR returned 403 Forbidden on company_tickers.json "
                        "(common on cloud CI IPs or placeholder SEC_USER_AGENT); "
                        "continuing with %d seeded/cached CIK->SIC entries + overrides.",
                        len(cached_map),
                    )
                else:
                    raise

        # Step 2: Query SEC EDGAR submissions only for uncached CIKs (unless blocked)
        missing_ciks = (
            []
            if sec_blocked
            else sorted(
                {
                    row["cik"]
                    for row in rows
                    if row.get("cik") and row["cik"] not in cached_map
                }
            )
        )
        logger.info(
            "CIK->SIC lookup: %d cached/seeded, %d new CIKs to fetch from SEC EDGAR.",
            len(cached_map),
            len(missing_ciks),
        )
        new_records: list[dict[str, Any]] = []
        for idx, cik in enumerate(missing_ciks, start=1):
            try:
                rec = self.fetch_cik_sic(cik)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 403:
                    logger.warning(
                        "SEC EDGAR returned 403 Forbidden while fetching CIK %s (%d/%d); "
                        "stopping live EDGAR lookups and using cached/seeded SIC map.",
                        cik,
                        idx,
                        len(missing_ciks),
                    )
                    break
                raise
            cached_map[cik] = rec
            new_records.append(rec)
            if idx % checkpoint_every == 0:
                updated_df = pl.DataFrame(list(cached_map.values()), schema=CACHE_SCHEMA)
                self.save_cache(updated_df, effective_cache_path)
                logger.info("Checkpointed SEC CIK->SIC cache (%d/%d).", idx, len(missing_ciks))

        if new_records or (seed_cik_map and not effective_cache_path.exists()):
            updated_df = pl.DataFrame(list(cached_map.values()), schema=CACHE_SCHEMA)
            self.save_cache(updated_df, effective_cache_path)

        # Step 3: Assemble enriched rows and apply explicit ticker overrides
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        enriched: list[dict[str, Any]] = []
        override_hits = 0
        for row in rows:
            cik = row.get("cik")
            sic_code: str | None = None
            sic_desc: str | None = None
            if cik and cik in cached_map:
                sic_code = cached_map[cik].get("sic_code")
                sic_desc = cached_map[cik].get("sic_description")

            canonical_sym = normalize_ticker_canonical(row["symbol"])
            if canonical_sym in overrides:
                industry, sector = overrides[canonical_sym]
                override_hits += 1
            else:
                industry, sector = mapper.lookup(sic_code)

            enriched.append(
                {
                    "symbol": canonical_sym,
                    "name": row.get("name") or "",
                    "type": row.get("type") or "CS",
                    "primary_exchange": row.get("primary_exchange") or "",
                    "cik": cik,
                    "sic_code": sic_code,
                    "sic_description": sic_desc,
                    "industry": industry,
                    "sector": sector,
                    "active": bool(row.get("active", True)),
                    "updated_at": now_iso,
                }
            )

        schema = {
            "symbol": pl.Utf8,
            "name": pl.Utf8,
            "type": pl.Utf8,
            "primary_exchange": pl.Utf8,
            "cik": pl.Utf8,
            "sic_code": pl.Utf8,
            "sic_description": pl.Utf8,
            "industry": pl.Utf8,
            "sector": pl.Utf8,
            "active": pl.Boolean,
            "updated_at": pl.Utf8,
        }
        result = pl.DataFrame(enriched, schema=schema).sort("symbol")
        unclassified = result.filter(pl.col("industry") == "Unclassified").height
        pct_unc = (unclassified / result.height * 100.0) if result.height else 0.0
        logger.info(
            "Enriched %d tickers with SIC->Industry (%d overrides applied, unclassified=%d / %.2f%%).",
            result.height,
            override_hits,
            unclassified,
            pct_unc,
        )
        return result
