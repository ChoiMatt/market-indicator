"""Keyless Nasdaq Trader public symbol directory client (nasdaqlisted + otherlisted)."""

from __future__ import annotations

import logging
import re

import httpx
import polars as pl

from config.settings import Settings
from src.ingest.rate_limit import TokenBucketRateLimiter, request_with_retry
from src.ingest.sic_mapper import normalize_ticker_canonical

logger = logging.getLogger(__name__)

NASDAQ_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"

# Map Nasdaq Trader single-char exchange codes to standard MICs
EXCHANGE_MIC_MAP: dict[str, str] = {
    "Q": "XNAS",
    "G": "XNAS",
    "S": "XNAS",
    "N": "XNYS",
    "A": "XASE",
    "P": "ARCX",
    "Z": "BATS",
    "V": "IEXG",
}

# Symbol patterns indicating non-common securities (preferreds, warrants, rights, units, test)
_NON_COMMON_SYMBOL_RE = re.compile(
    r"[\$\+\=\^\#\*~]"
    r"|-(?:W|WS|WT|U|R|P|PR|CL)$"
    r"|\.(?:W|WS|WT|U|R|P|PR)$",
    re.IGNORECASE,
)

# Security Name patterns for preferreds, warrants, units, rights, debt notes, ETNs, and CEFs
# Carefully written to preserve REITs ("Real Estate Investment Trust") and ADRs ("American Depositary").
_NON_COMMON_NAME_RE = re.compile(
    r"\b("
    r"warrants?|rights?|units?|"
    r"preferred|preference|pref\.|"
    r"subordinated|debentures?|notes?\s+due|senior\s+notes?|baby\s+bonds?|"
    r"exchange[\s\-]traded\s+(?:fund|note|product)|etf|etn|"
    r"contingent\s+value\s+right|cvr|"
    r"closed[\s\-]end|"
    r"muni(?:yield|holdings|assets|fund|cipal)|"
    r"(?:income|municipal|muni|bond|credit|dividend|opportunity|opportunities|strategic|"
    r"high[\s\-]yield|tax[\s\-]free|total\s+return|equity\s+income|multi[\s\-]sector|"
    r"floating\s+rate|global\s+income|term|equity|infrastructure|strategies|strategy|"
    r"solutions|investment|diversified|realty|real\s+estate|innovation|all[\s\-]star|"
    r"value|managed\s+municipals?)\s+(?:fund|portfolio)|"
    r"royalty\s+trust|acquisition\s+corp(?:oration)?\.?\s*(?:warrant|unit|right)"
    r")\b"
    r"|\b\d+(?:\.\d+)?%\s*(?:series|notes|debentures|senior|subordinated|preferred|cumulative)",
    re.IGNORECASE,
)

# Closed-End Fund sponsors issuing listed Trust / Fund / Portfolio shares (1940-Act CEFs)
_CEF_SPONSOR_NAME_RE = re.compile(
    r"\b(?:blackrock|nuveen|pimco|gabelli|eaton\s+vance|cohen\s*&\s*steers|doubleline|"
    r"guggenheim|western\s+asset|invesco|franklin|royce|adams\s+diversified|"
    r"liberty\s+all[\s\-]star|cornerstone|tortoise|first\s+trust|calamos|flaherty|"
    r"kayne\s+anderson|abrdn|john\s+hancock|mfs|putnam|virtus|allspring|neuberger\s+berman|"
    r"alliancebernstein|templeton|sprucegrove|tcw|tekla|destiny\s+tech100|pershing\s+square\s+usa)\b"
    r".*\b(?:fund|trust|portfolio|income|opportunities|energy\s+infrastructure|ltd|inc)\b",
    re.IGNORECASE,
)

# Known BDCs / operating lenders whose names contain "Fund" yet trade as specialty-credit equities
_EXPLICIT_KEEP_SYMBOLS = frozenset({"BXSL", "MSDL"})

# Depositary Shares are preferreds UNLESS explicitly "American Depositary Shares/Receipts" (ADRs)
_DEPOSITARY_PREF_RE = re.compile(r"\bdepositary\s+shares?\b", re.IGNORECASE)
_ADR_NAME_RE = re.compile(
    r"\b(?:american\s+depositary|adr\b|ads\b|sponsored\s+adr|new\s+york\s+registry\s+shares)\b",
    re.IGNORECASE,
)
_REIT_NAME_RE = re.compile(r"\breal\s+estate\s+investment\s+trust\b|\breit\b", re.IGNORECASE)


def is_common_or_adr(symbol: str, security_name: str, *, is_etf: bool, is_test: bool) -> bool:
    """Return True if a Nasdaq Trader listing is an active US Common Stock or ADR."""
    if is_etf or is_test:
        return False
    if not symbol or _NON_COMMON_SYMBOL_RE.search(symbol):
        return False
    # Reject symbols with spaces or weird characters after normalization
    if not re.fullmatch(r"[A-Z0-9]+(?:\.[A-Z])?", symbol):
        return False

    name = security_name.strip()
    if not name:
        return True

    if symbol in _EXPLICIT_KEEP_SYMBOLS:
        return True

    is_adr = bool(_ADR_NAME_RE.search(name))
    if _DEPOSITARY_PREF_RE.search(name) and not is_adr:
        return False

    if _CEF_SPONSOR_NAME_RE.search(name):
        # Preserve legitimate REITs (e.g., "Franklin BSP Realty Trust") and operating asset managers
        if re.search(r"\b(?:realty|property|mortgage|hotel|real\s+estate)\s+trust\b", name, re.IGNORECASE):
            pass
        elif re.search(
            r"\b(?:fund|trust|portfolio|opportunities|municipal|muni|income|dividend|yield|"
            r"strategies|energy\s+infrastructure|tech100|pershing\s+square\s+usa)\b",
            name,
            re.IGNORECASE,
        ):
            return False

    if _NON_COMMON_NAME_RE.search(name):
        # Preserve legitimate REITs unless they are preferred shares / notes / warrants
        if _REIT_NAME_RE.search(name) and not re.search(
            r"\b(preferred|preference|warrant|unit|right|notes|debenture|depositary)\b",
            name,
            re.IGNORECASE,
        ):
            return True
        return False

    return True


def _normalize_nasdaq_symbol(raw_symbol: str) -> str:
    """Convert Nasdaq Trader / CQS symbol formatting to Alpaca canonical dot format (`BRK.B`)."""
    cleaned = raw_symbol.strip().upper()
    # Preserve special non-common markers so `_NON_COMMON_SYMBOL_RE` can reject them accurately
    if any(ch in cleaned for ch in "$+=^#*~"):
        return cleaned
    # ACT/CQS share-class space (e.g. "BRK B" -> "BRK.B")
    if " " in cleaned:
        parts = cleaned.split()
        if len(parts) == 2 and len(parts[1]) == 1 and parts[1].isalpha():
            return f"{parts[0]}.{parts[1]}"
    return normalize_ticker_canonical(cleaned)


def parse_nasdaq_listed_text(text: str) -> list[dict[str, object]]:
    """Parse pipe-delimited `nasdaqlisted.txt` into normalized equity records."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return []
    header = [h.strip() for h in lines[0].split("|")]
    idx = {name: i for i, name in enumerate(header)}

    records: list[dict[str, object]] = []
    for line in lines[1:]:
        if line.startswith("File Creation Time"):
            break
        parts = line.split("|")
        if len(parts) < 7:
            continue
        raw_sym = parts[idx.get("Symbol", 0)].strip()
        name = parts[idx.get("Security Name", 1)].strip()
        mkt_cat = parts[idx.get("Market Category", 2)].strip().upper()
        test_issue = parts[idx.get("Test Issue", 3)].strip().upper() == "Y"
        etf = parts[idx.get("ETF", 6)].strip().upper() == "Y"
        next_shares = (
            parts[idx["NextShares"]].strip().upper() == "Y"
            if "NextShares" in idx and len(parts) > idx["NextShares"]
            else False
        )
        symbol = _normalize_nasdaq_symbol(raw_sym)
        if not is_common_or_adr(symbol, name, is_etf=etf or next_shares, is_test=test_issue):
            continue

        sec_type = "ADRC" if _ADR_NAME_RE.search(name) else "CS"
        records.append(
            {
                "symbol": symbol,
                "name": name,
                "type": sec_type,
                "primary_exchange": EXCHANGE_MIC_MAP.get(mkt_cat, "XNAS"),
                "cik": None,
                "active": True,
            }
        )
    return records


def parse_other_listed_text(text: str, *, allowed_exchanges: set[str] | None = None) -> list[dict[str, object]]:
    """Parse pipe-delimited `otherlisted.txt` (NYSE, NYSE American, ARCA, BATS, IEX)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return []
    header = [h.strip() for h in lines[0].split("|")]
    idx = {name: i for i, name in enumerate(header)}

    records: list[dict[str, object]] = []
    for line in lines[1:]:
        if line.startswith("File Creation Time"):
            break
        parts = line.split("|")
        if len(parts) < 7:
            continue
        act_sym = parts[idx.get("ACT Symbol", 0)].strip()
        name = parts[idx.get("Security Name", 1)].strip()
        exch_code = parts[idx.get("Exchange", 2)].strip().upper()
        cqs_sym = parts[idx.get("CQS Symbol", 3)].strip()
        etf = parts[idx.get("ETF", 4)].strip().upper() == "Y"
        test_issue = parts[idx.get("Test Issue", 6)].strip().upper() == "Y"

        # Prefer CQS Symbol (uses dot notation like BRK.B), falling back to ACT Symbol
        raw_sym = cqs_sym or act_sym
        symbol = _normalize_nasdaq_symbol(raw_sym)

        # Also check ACT Symbol for preferred/warrant suffix codes (e.g. "BAC$P", "XYZ+")
        if _NON_COMMON_SYMBOL_RE.search(act_sym):
            continue
        if not is_common_or_adr(symbol, name, is_etf=etf, is_test=test_issue):
            continue

        mic = EXCHANGE_MIC_MAP.get(exch_code, "")
        if allowed_exchanges and mic not in allowed_exchanges:
            continue

        sec_type = "ADRC" if _ADR_NAME_RE.search(name) else "CS"
        records.append(
            {
                "symbol": symbol,
                "name": name,
                "type": sec_type,
                "primary_exchange": mic or exch_code,
                "cik": None,
                "active": True,
            }
        )
    return records


class NasdaqDirectoryClient:
    """Keyless client for official Nasdaq Trader US equity symbol directories."""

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

    def __enter__(self) -> NasdaqDirectoryClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def fetch_us_equity_universe(self) -> pl.DataFrame:
        """Fetch active US Common Stocks + ADRs from `nasdaqlisted.txt` and `otherlisted.txt`."""
        nasdaq_resp = request_with_retry(
            self._client,
            "GET",
            self._settings.nasdaq_listed_url,
            limiter=self._limiter,
        )
        other_resp = request_with_retry(
            self._client,
            "GET",
            self._settings.other_listed_url,
            limiter=self._limiter,
        )

        allowed = set(self._settings.major_us_exchanges)
        rows = parse_nasdaq_listed_text(nasdaq_resp.text)
        rows.extend(parse_other_listed_text(other_resp.text, allowed_exchanges=allowed))

        schema = {
            "symbol": pl.Utf8,
            "name": pl.Utf8,
            "type": pl.Utf8,
            "primary_exchange": pl.Utf8,
            "cik": pl.Utf8,
            "active": pl.Boolean,
        }
        if not rows:
            return pl.DataFrame(schema=schema)

        df = (
            pl.DataFrame(rows, schema=schema)
            .unique(subset=["symbol"], keep="first")
            .sort("symbol")
        )
        logger.info(
            "Loaded %d active US common/ADR symbols from Nasdaq Trader directory.",
            df.height,
        )
        return df
