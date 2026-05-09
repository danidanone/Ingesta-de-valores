"""Protocols for dependency injection."""
from __future__ import annotations

from typing import Protocol, TypeVar, runtime_checkable

from .exceptions import CollectorError, StorageError
from .result import Result
from .types import (
    Candle,
    CandleUpdate,
    FearGreedPoint,
    GlobalMetrics,
    HealthStatus,
    NewsSentiment,
)

T = TypeVar("T")


@runtime_checkable
class DataSource(Protocol[T]):
    """Protocol for external data sources."""

    name: str

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[T], CollectorError]:
        ...

    def health_check(self) -> HealthStatus:
        ...


@runtime_checkable
class Storage(Protocol):
    """Storage protocol for persistence layer."""

    def init(self) -> None:
        ...

    def ping(self) -> bool:
        ...

    def upsert_candles(self, candles: list[Candle]) -> int:
        ...

    def batch_update_sentiment(self, updates: list[CandleUpdate]) -> int:
        ...

    def upsert_global_metrics(self, snapshots: list[GlobalMetrics]) -> None:
        ...

    def upsert_fear_greed_cache(self, rows: list[FearGreedPoint]) -> None:
        ...

    def upsert_news_cache(self, rows: list[NewsSentiment]) -> None:
        ...

    def get_last_open_time(self, symbol: str, interval: str) -> int | None:
        ...

    def get_candles_range(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> list[dict]:
        ...

    def get_global_metrics_range(self, start_ms: int, end_ms: int) -> list[dict]:
        ...

    def get_fear_greed_cache(self, start_ms: int, end_ms: int) -> list[tuple[int, int, str]]:
        ...

    def count_fear_greed_cache(self) -> int:
        ...

    def get_oldest_fear_greed_ts(self) -> int | None:
        ...

    def get_news_cache_range(self, symbol: str, start_ms: int, end_ms: int) -> list[tuple[int, float | None, int | None, int | None, int | None, bool]]:
        ...

    def count_all_candles(self) -> int:
        ...

    def close(self) -> None:
        ...
