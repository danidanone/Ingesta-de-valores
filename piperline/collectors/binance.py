"""Binance collectors for klines, funding, and long/short ratio."""
from __future__ import annotations

import logging
from typing import Any

from ..core.types import Candle, FundingRatePoint, LongShortRatioPoint
from ..core.result import Err, Result
from ..core.exceptions import CollectorError
from ..config.settings import Settings
from ..http.client import HttpClient
from ..observability.metrics import MetricsRegistry
from .base import AbstractCollector

log = logging.getLogger(__name__)


class KlinesCollector(AbstractCollector[Candle]):
    """Binance spot OHLCV collector."""

    name = "binance_klines"

    def __init__(
        self,
        settings: Settings,
        http: HttpClient,
        metrics: MetricsRegistry | None = None,
        per_page: int = 1000,
    ) -> None:
        super().__init__(settings, http, metrics)
        self._per_page = per_page

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[Candle], CollectorError]:
        interval_ms = self._settings.interval_ms[interval]
        cursor = start_ms
        candles: list[Candle] = []

        while cursor < end_ms:
            params = {
                "symbol": symbol,
                "interval": interval,
                "startTime": cursor,
                "endTime": end_ms,
                "limit": self._per_page,
            }
            resp = self._http.get_json(self._settings.endpoints.klines, params, label=f"klines_{symbol}_{interval}")
            if isinstance(resp, Err):
                return self._err(str(resp.error), retryable=resp.error.retryable)

            data = resp.value
            if not data:
                break

            for k in data:
                try:
                    o = float(k[1])
                    c = float(k[4])
                    candle = Candle(
                        symbol=symbol,
                        interval=interval,
                        open_time=int(k[0]),
                        open=o,
                        high=float(k[2]),
                        low=float(k[3]),
                        close=c,
                        volume=float(k[5]),
                        close_time=int(k[6]),
                        quote_volume=float(k[7]),
                        trades=int(k[8]),
                        taker_buy_vol=float(k[9]),
                        return_pct=round((c - o) / o * 100, 6) if o else None,
                    )
                except (TypeError, ValueError, IndexError):
                    continue

                if not self._validate_candle(candle, interval_ms):
                    continue
                candles.append(candle)

            if len(data) < self._per_page:
                break
            cursor = int(data[-1][0]) + interval_ms

        return self._ok(candles)

    def fetch_latest(self, symbol: str, interval: str, n: int = 2) -> Result[list[Candle], CollectorError]:
        params = {"symbol": symbol, "interval": interval, "limit": n}
        resp = self._http.get_json(self._settings.endpoints.klines, params, label=f"klines_latest_{symbol}_{interval}")
        if isinstance(resp, Err):
            return self._err(str(resp.error), retryable=resp.error.retryable)

        data = resp.value
        candles: list[Candle] = []
        interval_ms = self._settings.interval_ms[interval]
        for k in data or []:
            try:
                o = float(k[1])
                c = float(k[4])
                candle = Candle(
                    symbol=symbol,
                    interval=interval,
                    open_time=int(k[0]),
                    open=o,
                    high=float(k[2]),
                    low=float(k[3]),
                    close=c,
                    volume=float(k[5]),
                    close_time=int(k[6]),
                    quote_volume=float(k[7]),
                    trades=int(k[8]),
                    taker_buy_vol=float(k[9]),
                    return_pct=round((c - o) / o * 100, 6) if o else None,
                )
            except (TypeError, ValueError, IndexError):
                continue

            if not self._validate_candle(candle, interval_ms):
                continue
            candles.append(candle)

        return self._ok(candles)

    def _validate_candle(self, candle: Candle, interval_ms: int) -> bool:
        if candle.high < candle.low:
            return False
        if candle.volume < 0:
            return False
        if candle.open_time % interval_ms != 0:
            return False
        return True


class FundingCollector(AbstractCollector[FundingRatePoint]):
    """Binance futures funding rate collector."""

    name = "binance_funding"

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[FundingRatePoint], CollectorError]:
        cursor = start_ms
        points: list[FundingRatePoint] = []

        while cursor < end_ms:
            params = {
                "symbol": symbol,
                "startTime": cursor,
                "endTime": end_ms,
                "limit": 1000,
            }
            resp = self._http.get_json(self._settings.endpoints.funding, params, label=f"funding_{symbol}")
            if isinstance(resp, Err):
                return self._err(str(resp.error), retryable=resp.error.retryable)

            data = resp.value
            if not data:
                break

            for item in data:
                try:
                    ts = int(item["fundingTime"])
                    rate = float(item["fundingRate"])
                except (KeyError, TypeError, ValueError):
                    continue

                if not (-0.0075 <= rate <= 0.0075):
                    continue
                points.append(FundingRatePoint(ts_ms=ts, funding_rate=rate))

            if len(data) < 1000:
                break
            cursor = int(data[-1]["fundingTime"]) + 1

        return self._ok(points)


class LSRatioCollector(AbstractCollector[LongShortRatioPoint]):
    """Binance futures long/short ratio collector."""

    name = "binance_ls_ratio"

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[LongShortRatioPoint], CollectorError]:
        period = self._settings.binance_ls_period.get(interval, interval)
        cursor = start_ms
        points: list[LongShortRatioPoint] = []

        while cursor < end_ms:
            params = {
                "symbol": symbol,
                "period": period,
                "startTime": cursor,
                "endTime": end_ms,
                "limit": 500,
            }
            resp = self._http.get_json(self._settings.endpoints.ls_ratio, params, label=f"ls_ratio_{symbol}_{interval}")
            if isinstance(resp, Err):
                return self._err(str(resp.error), retryable=resp.error.retryable)

            data = resp.value
            if not data:
                break

            for item in data:
                try:
                    ts = int(item["timestamp"])
                    ratio = float(item["longShortRatio"])
                except (KeyError, TypeError, ValueError):
                    continue

                long_pct, short_pct = self._derive_long_short_pct(ratio)
                if long_pct is None:
                    continue
                points.append(
                    LongShortRatioPoint(
                        ts_ms=ts,
                        ratio=ratio,
                        long_pct=long_pct,
                        short_pct=short_pct,
                    )
                )

            if len(data) < 500:
                break
            cursor = int(data[-1]["timestamp"]) + 1

        return self._ok(points)

    def _derive_long_short_pct(self, ratio: float) -> tuple[float | None, float | None]:
        if ratio <= 0:
            return None, None
        long_pct = ratio / (1.0 + ratio) * 100.0
        short_pct = 100.0 - long_pct
        return round(long_pct, 4), round(short_pct, 4)
