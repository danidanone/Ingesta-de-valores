"""Bybit collectors."""
from __future__ import annotations

from ..core.types import OpenInterestPoint
from ..core.result import Err, Result
from ..core.exceptions import CollectorError
from ..config.settings import Settings
from ..http.client import HttpClient
from ..observability.metrics import MetricsRegistry
from .base import AbstractCollector


class OpenInterestCollector(AbstractCollector[OpenInterestPoint]):
    """Bybit v5 open interest collector."""

    name = "bybit_open_interest"

    def __init__(self, settings: Settings, http: HttpClient, metrics: MetricsRegistry | None = None) -> None:
        super().__init__(settings, http, metrics)

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[OpenInterestPoint], CollectorError]:
        bybit_interval = self._settings.bybit_oi_interval.get(interval, "15min")
        cursor = end_ms
        points: list[OpenInterestPoint] = []

        while True:
            params = {
                "category": "linear",
                "symbol": symbol,
                "intervalTime": bybit_interval,
                "startTime": start_ms,
                "endTime": cursor,
                "limit": 200,
            }
            resp = self._http.get_json(self._settings.endpoints.bybit_oi, params, label=f"bybit_oi_{symbol}_{interval}")
            if isinstance(resp, Err):
                return self._err(str(resp.error), retryable=resp.error.retryable)

            data = resp.value or {}
            result_list = data.get("result", {}).get("list", []) if isinstance(data, dict) else []
            if not result_list:
                break

            for item in result_list:
                try:
                    ts = int(item["timestamp"])
                    oi = float(item["openInterest"])
                except (KeyError, TypeError, ValueError):
                    continue
                if ts < start_ms or ts > end_ms:
                    continue
                if oi < 0:
                    continue
                points.append(OpenInterestPoint(ts_ms=ts, open_interest=oi))

            next_cursor = data.get("result", {}).get("nextPageCursor") if isinstance(data, dict) else None
            if not next_cursor or len(result_list) < 200:
                break
            oldest = int(result_list[-1]["timestamp"])
            if oldest <= start_ms:
                break
            cursor = oldest - 1

        return self._ok(points)
