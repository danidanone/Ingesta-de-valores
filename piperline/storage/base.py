"""Storage base class."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..core.types import Candle, CandleUpdate, FearGreedPoint, GlobalMetrics, NewsSentiment


class StorageBase(ABC):
    """Abstract storage interface."""

    @abstractmethod
    def init(self) -> None:
        ...

    @abstractmethod
    def ping(self) -> bool:
        ...

    @abstractmethod
    def upsert_candles(self, candles: list[Candle]) -> int:
        ...

    @abstractmethod
    def batch_update_sentiment(self, updates: list[CandleUpdate]) -> int:
        ...

    @abstractmethod
    def upsert_global_metrics(self, snapshots: list[GlobalMetrics]) -> None:
        ...

    @abstractmethod
    def upsert_fear_greed_cache(self, rows: list[FearGreedPoint]) -> None:
        ...

    @abstractmethod
    def upsert_news_cache(self, rows: list[NewsSentiment]) -> None:
        ...

    @abstractmethod
    def get_last_open_time(self, symbol: str, interval: str) -> int | None:
        ...

    @abstractmethod
    def get_candles_range(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> list[dict]:
        ...

    @abstractmethod
    def get_global_metrics_range(self, start_ms: int, end_ms: int) -> list[dict]:
        ...

    @abstractmethod
    def get_fear_greed_cache(self, start_ms: int, end_ms: int) -> list[tuple[int, int, str]]:
        ...

    @abstractmethod
    def count_fear_greed_cache(self) -> int:
        ...

    @abstractmethod
    def get_oldest_fear_greed_ts(self) -> int | None:
        ...

    @abstractmethod
    def get_news_cache_range(self, symbol: str, start_ms: int, end_ms: int) -> list[tuple[int, float | None, int | None, int | None, int | None, bool]]:
        ...

    @abstractmethod
    def count_all_candles(self) -> int:
        ...

    @abstractmethod
    def close(self) -> None:
        ...
