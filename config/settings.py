"""Typed application settings loaded from environment variables and `.env` (1-API-Key Stack)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings for the streamlined $0/month, 1-API-key stack."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 1. Alpaca Market Data API (the ONLY API key required; free paper-trading keys work)
    alpaca_api_key: str = ""
    alpaca_secret_key: str = ""
    # Uses `sip` (valid on `/v2/stocks/bars` when `end` is on a settled session and
    # <= now_utc - 16m). Set to `iex` only if you want live intraday single-exchange bars.
    alpaca_feed: Literal["sip", "iex"] = "sip"
    alpaca_data_base_url: str = "https://data.alpaca.markets"
    alpaca_rate_limit_per_min: int = Field(default=180, ge=1, le=200)
    alpaca_batch_size_daily: int = Field(default=100, ge=1, le=200)
    alpaca_batch_size_backfill: int = Field(default=25, ge=1, le=100)

    # 2. Keyless Nasdaq Trader Symbol Directories
    nasdaq_listed_url: str = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
    other_listed_url: str = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"

    # 3. Keyless SEC EDGAR (custom User-Agent with contact email is required by SEC policy)
    sec_user_agent: str = "USMarketMonitor contact@example.com"
    sec_rate_limit_per_sec: float = Field(default=8.0, gt=0.0, le=10.0)

    # 4. Keyless S&P 500 Public CSV Fallback (paired with yfinance ^GSPC & SPY proxy)
    fred_csv_url: str = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500"

    # Optional Notifications
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""
    public_dashboard_url: str = ""

    # Paths
    data_dir: Path = PROJECT_ROOT / "data"
    site_dir: Path = PROJECT_ROOT / "site"
    sic_map_path: Path = PROJECT_ROOT / "config" / "sic_industry_map.csv"
    ticker_overrides_path: Path = PROJECT_ROOT / "config" / "ticker_industry_overrides.csv"
    sec_sic_seed_path: Path = PROJECT_ROOT / "config" / "sec_sic_seed.csv.gz"

    # Analytics, Bootstrap & Health Guards
    min_price: float = 5.0
    min_breadth_volume: int = 300_000
    min_momentum_dollar_volume: float = 5_000_000.0
    momentum_return_threshold: float = 0.20
    pulse_return_threshold: float = 0.04
    min_industry_base: int = 20
    min_breadth_universe_size: int = 1500
    bootstrap_trading_days: int = 200  # Gives full 6-month (126d+) Section 3 chart on Day 1
    weekly_refresh_trading_days: int = 140  # Safely covers 84d Δlift lookback against split drift
    min_empirical_mli_days: int = 500  # Switch from 10y reference bands once 500+ PIT days exist

    # Major US exchanges covered by consolidated SIP
    major_us_exchanges: tuple[str, ...] = ("XNYS", "XNAS", "XASE", "ARCX", "BATS", "IEXG")

    @field_validator(
        "data_dir", "site_dir", "sic_map_path", "ticker_overrides_path", "sec_sic_seed_path",
        mode="before",
    )
    @classmethod
    def _resolve_path(cls, value: str | Path) -> Path:
        p = Path(value)
        if not p.is_absolute():
            return PROJECT_ROOT / p
        return p

    @property
    def bars_dir(self) -> Path:
        return self.data_dir / "bars"

    @property
    def tickers_path(self) -> Path:
        return self.data_dir / "tickers.parquet"

    @property
    def cik_sic_cache_path(self) -> Path:
        return self.data_dir / "cik_sic_cache.parquet"

    @property
    def sp500_path(self) -> Path:
        return self.data_dir / "sp500.parquet"

    @property
    def outputs_dir(self) -> Path:
        return self.data_dir / "outputs"

    @property
    def daily_breadth_path(self) -> Path:
        return self.outputs_dir / "daily_breadth.parquet"

    @property
    def daily_breadth_csv_path(self) -> Path:
        return self.outputs_dir / "daily_breadth.csv"

    @property
    def industry_daily_path(self) -> Path:
        return self.outputs_dir / "industry_daily.parquet"

    @property
    def reports_dir(self) -> Path:
        return self.outputs_dir / "reports"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
