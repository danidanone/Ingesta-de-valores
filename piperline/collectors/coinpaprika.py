"""CoinPaprika collectors."""
from __future__ import annotations

import time

from ..core.types import GlobalMetrics
from ..core.result import Err, Result
from ..core.exceptions import CollectorError
from ..config.settings import Settings
from ..http.client import HttpClient
from ..observability.metrics import MetricsRegistry
from .base import AbstractCollector


class GlobalMetricsCollector(AbstractCollector[GlobalMetrics]):
    """Global market metrics collector."""

    name = "coinpaprika_global"

    def __init__(self, settings: Settings, http: HttpClient, metrics: MetricsRegistry | None = None) -> None:
        super().__init__(settings, http, metrics)

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[GlobalMetrics], CollectorError]:
        resp = self._http.get_json(self._settings.endpoints.paprika_global, label="paprika_global")
        if isinstance(resp, Err):
            return self._err(str(resp.error), retryable=resp.error.retryable)

        data = resp.value or {}
        try:
            total_mcap = float(data.get("market_cap_usd") or 0)
            btc_dom = float(data.get("bitcoin_dominance_percentage") or 0)
            volume_24h = float(data.get("volume_24h_usd") or 0)
            mcap_change = float(data.get("market_cap_change_24h") or 0)
        except (TypeError, ValueError):
            return self._err("Invalid global metrics payload", retryable=False)

        eth_dom = self._fetch_eth_dominance(total_mcap)
        gm = GlobalMetrics(
            fetched_at=int(time.time() * 1000),
            btc_dominance_pct=btc_dom,
            eth_dominance_pct=eth_dom,
            total_market_cap_usd=total_mcap,
            total_volume_24h_usd=volume_24h,
            mcap_change_24h_pct=mcap_change,
        )
        return self._ok([gm])

    def _fetch_eth_dominance(self, total_mcap_usd: float) -> float | None:
        if not total_mcap_usd or total_mcap_usd <= 0:
            return None

        url = self._settings.endpoints.paprika_ticker.format(ticker_id="eth-ethereum")
        resp = self._http.get_json(url, label="paprika_ticker_eth")
        if isinstance(resp, Err):
            return None

        data = resp.value or {}
        try:
            eth_mcap = float(data.get("quotes", {}).get("USD", {}).get("market_cap") or 0)
        except (TypeError, ValueError):
            return None
        if eth_mcap <= 0:
            return None
        return round(eth_mcap / total_mcap_usd * 100, 4)
