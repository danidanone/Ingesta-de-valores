"""Typed data models for the pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
import time


@dataclass(frozen=True)
class Candle:
    symbol: str
    interval: str
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_time: int
    quote_volume: float
    trades: int
    taker_buy_vol: float
    return_pct: float | None


@dataclass(frozen=True)
class FundingRatePoint:
    ts_ms: int
    funding_rate: float


@dataclass(frozen=True)
class LongShortRatioPoint:
    ts_ms: int
    ratio: float
    long_pct: float
    short_pct: float


@dataclass(frozen=True)
class OpenInterestPoint:
    ts_ms: int
    open_interest: float


@dataclass(frozen=True)
class FearGreedPoint:
    ts_ms: int
    value: int
    label: str


@dataclass(frozen=True)
class GlobalMetrics:
    fetched_at: int
    btc_dominance_pct: float | None
    eth_dominance_pct: float | None
    total_market_cap_usd: float | None
    total_volume_24h_usd: float | None
    mcap_change_24h_pct: float | None


@dataclass(frozen=True)
class LiquidationRecord:
    ts_ms: int
    side: str
    usd_value: float


@dataclass(frozen=True)
class LiquidationAgg:
    bucket_ms: int
    buy_usd: float | None
    sell_usd: float | None
    total_usd: float | None


@dataclass(frozen=True)
class NewsSentiment:
    symbol: str
    ts_ms: int
    sentiment_avg: float | None
    sentiment_pos: int | None
    sentiment_neg: int | None
    news_count: int | None
    fetch_ok: bool


@dataclass(frozen=True)
class CandleUpdate:
    symbol: str
    interval: str
    open_time: int
    funding_rate: float | None = None
    open_interest: float | None = None
    ls_ratio: float | None = None
    long_pct: float | None = None
    short_pct: float | None = None
    fear_greed: int | None = None
    fear_greed_label: str | None = None
    btc_dominance_pct: float | None = None
    eth_dominance_pct: float | None = None
    total_market_cap_usd: float | None = None
    total_volume_24h_usd: float | None = None
    mcap_change_24h_pct: float | None = None
    news_sentiment_avg: float | None = None
    news_sentiment_pos: int | None = None
    news_sentiment_neg: int | None = None
    news_count: int | None = None
    liq_buy_usd: float | None = None
    liq_sell_usd: float | None = None
    liq_total_usd: float | None = None

    def to_update_dict(self) -> dict[str, object]:
        """Return only the non-None fields for SQL UPDATE."""

        data = self.__dict__.copy()
        data.pop("symbol", None)
        data.pop("interval", None)
        data.pop("open_time", None)
        return {k: v for k, v in data.items() if v is not None}


@dataclass(frozen=True)
class HealthStatus:
    name: str
    ok: bool
    details: str = ""
    checked_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class PipelineStats:
    candles_inserted: int
    errors: int
    duration_seconds: float
