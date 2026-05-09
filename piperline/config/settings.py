"""Pydantic settings with validation."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .symbols import DEFAULT_SYMBOL_SPECS, SymbolSpec, symbol_specs_by_name


class Endpoints(BaseModel):
    klines: str = "https://api.binance.com/api/v3/klines"
    funding: str = "https://fapi.binance.com/fapi/v1/fundingRate"
    ls_ratio: str = "https://fapi.binance.com/futures/data/globalLongShortAccountRatio"
    bybit_oi: str = "https://api.bybit.com/v5/market/open-interest"
    fear_greed: str = "https://api.alternative.me/fng/"
    paprika_global: str = "https://api.coinpaprika.com/v1/global"
    paprika_ticker: str = "https://api.coinpaprika.com/v1/tickers/{ticker_id}"
    okx_liquidations: str = "https://www.okx.com/api/v5/public/liquidation-orders"


class BucketConfig(BaseModel):
    capacity: float
    refill_rate: float


def _default_bucket_config() -> dict[str, BucketConfig]:
    return {
        "fapi.binance.com": BucketConfig(capacity=150, refill_rate=150 / 60),
        "api.binance.com": BucketConfig(capacity=900, refill_rate=900 / 60),
        "api.bybit.com": BucketConfig(capacity=10, refill_rate=10.0),
        "api.alternative.me": BucketConfig(capacity=2, refill_rate=2.0),
        "www.okx.com": BucketConfig(capacity=8, refill_rate=8.0),
    }


class Settings(BaseSettings):
    """Application settings loaded from env and validated."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_nested_delimiter="__",
    )

    symbols: list[str] = Field(default_factory=lambda: [s.symbol for s in DEFAULT_SYMBOL_SPECS])
    intervals: list[str] = Field(default_factory=lambda: ["15m", "1h", "4h"])

    collect_interval_minutes: int = 15

    db_path: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[1] / "data" / "crypto.duckdb"
    )

    enable_news: bool = True
    news_window_minutes: int = 60

    request_timeout_seconds: float = 10.0
    max_retries: int = 3
    retry_backoff: float = 2.0
    jitter_base: float = 2.0

    http_circuit_threshold: int = 5
    http_circuit_cooldown_seconds: int = 120
    http_bucket_config: dict[str, BucketConfig] = Field(default_factory=_default_bucket_config)

    endpoints: Endpoints = Endpoints()

    bybit_oi_interval: dict[str, str] = Field(
        default_factory=lambda: {"15m": "15min", "1h": "1h", "4h": "4h"}
    )
    binance_ls_period: dict[str, str] = Field(
        default_factory=lambda: {"15m": "15m", "1h": "1h", "4h": "4h"}
    )

    max_gap_hours: int = 36
    watchdog_timeout_seconds: int = 300
    dead_letter_path: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[1] / "data" / "dead_letter.jsonl"
    )

    @field_validator("intervals")
    @classmethod
    def _validate_intervals(cls, value: list[str]) -> list[str]:
        allowed = {"15m", "1h", "4h"}
        for interval in value:
            if interval not in allowed:
                raise ValueError(f"Unsupported interval: {interval}")
        return value

    @model_validator(mode="after")
    def _validate_symbols(self) -> "Settings":
        allowed = symbol_specs_by_name()
        unknown = [s for s in self.symbols if s not in allowed]
        if unknown:
            raise ValueError(f"Unknown symbols: {unknown}")
        return self

    @property
    def interval_ms(self) -> dict[str, int]:
        return {
            "15m": 15 * 60 * 1000,
            "1h": 60 * 60 * 1000,
            "4h": 4 * 60 * 60 * 1000,
        }

    @property
    def symbol_specs(self) -> list[SymbolSpec]:
        allowed = symbol_specs_by_name()
        return [allowed[s] for s in self.symbols]

    def ensure_paths(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.dead_letter_path.parent.mkdir(parents=True, exist_ok=True)
