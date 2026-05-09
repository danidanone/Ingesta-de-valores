"""Alternative.me collectors."""
from __future__ import annotations

from ..core.types import FearGreedPoint
from ..core.result import Err, Result
from ..core.exceptions import CollectorError
from ..config.settings import Settings
from ..http.client import HttpClient
from ..observability.metrics import MetricsRegistry
from .base import AbstractCollector


class FearGreedCollector(AbstractCollector[FearGreedPoint]):
    """Fear and Greed Index collector."""

    name = "fear_greed"

    def __init__(self, settings: Settings, http: HttpClient, metrics: MetricsRegistry | None = None) -> None:
        super().__init__(settings, http, metrics)

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[FearGreedPoint], CollectorError]:
        days = max(1, int((end_ms - start_ms) / 86_400_000) + 2)
        params = {"limit": days, "format": "json"}
        resp = self._http.get_json(self._settings.endpoints.fear_greed, params, label="fear_greed")
        if isinstance(resp, Err):
            return self._err(str(resp.error), retryable=resp.error.retryable)

        data = resp.value or {}
        rows = []
        for entry in data.get("data", []):
            try:
                ts_s = int(entry["timestamp"])
                day_ms = (ts_s // 86400) * 86400 * 1000
                value = int(entry["value"])
                label = entry.get("value_classification", "Unknown")
            except (KeyError, TypeError, ValueError):
                continue

            if value < 0 or value > 100:
                continue
            rows.append(FearGreedPoint(ts_ms=day_ms, value=value, label=label))

        return self._ok(rows)
