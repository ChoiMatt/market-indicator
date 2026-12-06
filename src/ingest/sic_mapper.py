"""Map 4-digit SEC SIC codes to custom equity market industry buckets."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

UNCLASSIFIED_INDUSTRY = "Unclassified"
UNCLASSIFIED_SECTOR = "Unclassified"


@dataclass(frozen=True, slots=True)
class SicRule:
    sic_start: int
    sic_end: int
    industry: str
    sector: str
    priority: int

    @property
    def span(self) -> int:
        return self.sic_end - self.sic_start


class SicIndustryMapper:
    """Precedence-aware 4-digit SIC -> custom industry mapper."""

    def __init__(self, rules: list[SicRule]) -> None:
        # Higher precedence first: lower priority number, then narrower SIC span
        self._rules = sorted(rules, key=lambda r: (r.priority, r.span, r.sic_start))

    @classmethod
    def from_csv(cls, csv_path: Path) -> SicIndustryMapper:
        rules: list[SicRule] = []
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            filtered_lines = [
                line for line in fh if line.strip() and not line.lstrip().startswith("#")
            ]
        reader = csv.DictReader(filtered_lines)
        for row in reader:
            rules.append(
                SicRule(
                    sic_start=int(row["sic_start"].strip()),
                    sic_end=int(row["sic_end"].strip()),
                    industry=row["industry"].strip(),
                    sector=row["sector"].strip(),
                    priority=int(row.get("priority", 2)),
                )
            )
        return cls(rules)

    @property
    def industries(self) -> list[str]:
        return sorted({r.industry for r in self._rules})

    def lookup(self, sic_code: str | int | None) -> tuple[str, str]:
        """Return `(industry, sector)` for a 4-digit SIC code."""
        if sic_code is None:
            return UNCLASSIFIED_INDUSTRY, UNCLASSIFIED_SECTOR
        text = str(sic_code).strip()
        if not text:
            return UNCLASSIFIED_INDUSTRY, UNCLASSIFIED_SECTOR
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits:
            return UNCLASSIFIED_INDUSTRY, UNCLASSIFIED_SECTOR
        code = int(digits)
        for rule in self._rules:
            if rule.sic_start <= code <= rule.sic_end:
                return rule.industry, rule.sector
        return UNCLASSIFIED_INDUSTRY, UNCLASSIFIED_SECTOR


def normalize_ticker_canonical(symbol: str) -> str:
    """Normalize US ticker to canonical Alpaca/Massive dot notation (e.g., `BRK.B`)."""
    cleaned = symbol.strip().upper()
    return cleaned.replace("/", ".")


def edgar_ticker_candidates(symbol: str) -> list[str]:
    """Generate ticker lookup variants for SEC EDGAR matching (handles `BRK.B` vs `BRK-B`)."""
    canonical = normalize_ticker_canonical(symbol)
    variants = [canonical]
    if "." in canonical:
        variants.append(canonical.replace(".", "-"))
        variants.append(canonical.replace(".", ""))
    elif "-" in canonical:
        variants.append(canonical.replace("-", "."))
        variants.append(canonical.replace("-", ""))
    return list(dict.fromkeys(variants))
