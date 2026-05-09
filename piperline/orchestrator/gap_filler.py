"""Gap filling and backfill logic."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor

from ..config.settings import Settings
from ..core.result import Err
from ..core.protocols import Storage
from ..core.types import GlobalMetrics, FearGreedPoint
from ..observability.metrics import MetricsRegistry
from ..collectors.binance import KlinesCollector, FundingCollector
from ..collectors.alternative_me import FearGreedCollector
from ..collectors.coinpaprika import GlobalMetricsCollector
from ..collectors.enricher import Enricher

log = logging.getLogger(__name__)


class GapFiller:
    """Fill missing candles and backfill caches on startup."""

    def __init__(
        self,
        settings: Settings,
        storage: Storage,
        klines: KlinesCollector,
        funding: FundingCollector,
        fear_greed: FearGreedCollector,
        global_metrics: GlobalMetricsCollector,
        enricher: Enricher,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._klines = klines
        self._funding = funding
        self._fear_greed = fear_greed
        self._global = global_metrics
        self._enricher = enricher
        self._metrics = metrics or MetricsRegistry()

    def _align_ts_to_largest_interval(self, ts_ms: int) -> int:
        largest_ms = max(self._settings.interval_ms.values())
        return (ts_ms // largest_ms) * largest_ms

    def backfill_fear_greed(self, days: int = 30) -> None:
        existing = self._storage.count_fear_greed_cache()
        if existing >= 30:
            return

        now_ms = int(time.time() * 1000)
        start_ms = now_ms - days * 86_400_000
        res = self._fear_greed.fetch("GLOBAL", "1d", start_ms, now_ms)
        if isinstance(res, Err):
            return
        if res.value:
            self._storage.upsert_fear_greed_cache(res.value)

    def ensure_fg_covers_range(self, range_start_ms: int) -> None:
        oldest = self._storage.get_oldest_fear_greed_ts()
        if oldest is not None and oldest <= range_start_ms:
            return

        now_ms = int(time.time() * 1000)
        gap_needed = now_ms - range_start_ms
        days_needed = max(2, int(gap_needed / 86_400_000) + 2)
        start_ms = now_ms - days_needed * 86_400_000
        res = self._fear_greed.fetch("GLOBAL", "1d", start_ms, now_ms)
        if isinstance(res, Err):
            return
        if res.value:
            self._storage.upsert_fear_greed_cache(res.value)

    def fill_all_gaps(self) -> None:
        max_gap_hours = self._settings.max_gap_hours
        now_ms = int(time.time() * 1000)

        global_res = self._global.fetch("GLOBAL", "15m", 0, now_ms)
        if not isinstance(global_res, Err) and global_res.value:
            aligned_ts = self._align_ts_to_largest_interval(now_ms)
            prev_ts = aligned_ts - max(self._settings.interval_ms.values())
            snap = global_res.value[-1]
            snap_current = GlobalMetrics(
                fetched_at=aligned_ts,
                btc_dominance_pct=snap.btc_dominance_pct,
                eth_dominance_pct=snap.eth_dominance_pct,
                total_market_cap_usd=snap.total_market_cap_usd,
                total_volume_24h_usd=snap.total_volume_24h_usd,
                mcap_change_24h_pct=snap.mcap_change_24h_pct,
            )
            snap_prev = GlobalMetrics(
                fetched_at=prev_ts,
                btc_dominance_pct=snap.btc_dominance_pct,
                eth_dominance_pct=snap.eth_dominance_pct,
                total_market_cap_usd=snap.total_market_cap_usd,
                total_volume_24h_usd=snap.total_volume_24h_usd,
                mcap_change_24h_pct=snap.mcap_change_24h_pct,
            )
            self._storage.upsert_global_metrics([snap_prev, snap_current])

        fg_res = self._fear_greed.fetch("GLOBAL", "1d", now_ms - 3 * 86_400_000, now_ms)
        if not isinstance(fg_res, Err) and fg_res.value:
            latest = sorted(fg_res.value, key=lambda p: p.ts_ms)[-1]
            self._storage.upsert_fear_greed_cache([latest])

        self.backfill_fear_greed(days=30)

        actual_range_start = now_ms
        for symbol in self._settings.symbols:
            for interval in self._settings.intervals:
                last = self._storage.get_last_open_time(symbol, interval)
                if last:
                    actual_range_start = min(actual_range_start, last)

        if actual_range_start == now_ms:
            actual_range_start = now_ms - max_gap_hours * 3_600_000
        self.ensure_fg_covers_range(actual_range_start)

        def _fill_symbol(symbol: str) -> None:
            range_start = now_ms
            for interval in self._settings.intervals:
                last = self._storage.get_last_open_time(symbol, interval)
                if last:
                    range_start = min(range_start, last)

            gap_total_ms = now_ms - range_start
            if gap_total_ms > max_gap_hours * 3_600_000:
                range_start = now_ms - max_gap_hours * 3_600_000

            funding_res = self._funding.fetch(symbol, "15m", range_start, now_ms)
            funding_data = funding_res.value if not isinstance(funding_res, Err) else None

            for interval in self._settings.intervals:
                last = self._storage.get_last_open_time(symbol, interval)
                if last is None:
                    continue

                ms_per = self._settings.interval_ms[interval]
                gap_ms = now_ms - last
                if gap_ms <= ms_per * 2:
                    continue

                fetch_from = max(last + ms_per, range_start)
                klines_res = self._klines.fetch(symbol, interval, fetch_from, now_ms)
                if isinstance(klines_res, Err) or not klines_res.value:
                    continue

                self._storage.upsert_candles(klines_res.value)
                self._enricher.enrich_range(
                    symbol,
                    interval,
                    fetch_from,
                    now_ms,
                    prefetched_funding=funding_data,
                )

        with ThreadPoolExecutor(max_workers=len(self._settings.symbols)) as executor:
            list(executor.map(_fill_symbol, self._settings.symbols))
