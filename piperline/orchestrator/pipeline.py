"""Pipeline orchestration logic."""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..config.settings import Settings
from ..core.exceptions import PipelineError
from ..core.result import Err, Ok, Result
from ..core.types import PipelineStats, NewsSentiment, GlobalMetrics, FearGreedPoint
from ..core.protocols import Storage
from ..observability.metrics import MetricsRegistry
from ..collectors.binance import KlinesCollector, FundingCollector
from ..collectors.binance import LSRatioCollector
from ..collectors.bybit import OpenInterestCollector
from ..collectors.alternative_me import FearGreedCollector
from ..collectors.coinpaprika import GlobalMetricsCollector
from ..collectors.news import NewsCollector
from ..collectors.enricher import Enricher

log = logging.getLogger(__name__)


class DeadLetterQueue:
    """Simple file-based dead letter queue."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, payload: dict) -> None:
        with self._lock:
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload) + "\n")


class Pipeline:
    """Collect and enrich data for one cycle."""

    def __init__(
        self,
        settings: Settings,
        storage: Storage,
        klines: KlinesCollector,
        funding: FundingCollector,
        ls_ratio: LSRatioCollector,
        open_interest: OpenInterestCollector,
        fear_greed: FearGreedCollector,
        global_metrics: GlobalMetricsCollector,
        news: NewsCollector,
        enricher: Enricher,
        metrics: MetricsRegistry | None = None,
        dlq: DeadLetterQueue | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._klines = klines
        self._funding = funding
        self._ls_ratio = ls_ratio
        self._open_interest = open_interest
        self._fear_greed = fear_greed
        self._global = global_metrics
        self._news = news
        self._enricher = enricher
        self._metrics = metrics or MetricsRegistry()
        self._dlq = dlq or DeadLetterQueue(settings.dead_letter_path)

    def collect_once(self) -> Result[PipelineStats, PipelineError]:
        start = time.time()
        errors = 0
        candles_inserted = 0
        now_ms = int(time.time() * 1000)

        try:
            # Global metrics
            global_res = self._global.fetch("GLOBAL", "15m", 0, now_ms)
            if isinstance(global_res, Err):
                errors += 1
            else:
                largest_ms = max(self._settings.interval_ms.values())
                aligned_ts = (now_ms // largest_ms) * largest_ms
                prev_ts = aligned_ts - largest_ms
                snap = global_res.value[-1] if global_res.value else None
                if snap is not None:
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

            # Fear and Greed cache
            fg_res = self._fear_greed.fetch("GLOBAL", "1d", now_ms - 3 * 86_400_000, now_ms)
            if isinstance(fg_res, Err):
                errors += 1
            else:
                if fg_res.value:
                    latest = sorted(fg_res.value, key=lambda p: p.ts_ms)[-1]
                    self._storage.upsert_fear_greed_cache([latest])

            # News cache
            if self._settings.enable_news:
                news_res = self._news.fetch_batch(self._settings.symbols, self._settings.news_window_minutes)
                if isinstance(news_res, Err):
                    errors += 1
                else:
                    base_ms = self._settings.interval_ms["15m"]
                    cycle_ts = (now_ms // base_ms) * base_ms
                    aligned_4h = (now_ms // max(self._settings.interval_ms.values())) * max(
                        self._settings.interval_ms.values()
                    )
                    prev_4h = aligned_4h - max(self._settings.interval_ms.values())

                    rows: list[NewsSentiment] = []
                    for item in news_res.value:
                        rows.append(
                            NewsSentiment(
                                symbol=item.symbol,
                                ts_ms=cycle_ts,
                                sentiment_avg=item.sentiment_avg,
                                sentiment_pos=item.sentiment_pos,
                                sentiment_neg=item.sentiment_neg,
                                news_count=item.news_count,
                                fetch_ok=item.fetch_ok,
                            )
                        )
                    for backfill_ts in (aligned_4h, prev_4h):
                        for item in news_res.value:
                            rows.append(
                                NewsSentiment(
                                    symbol=item.symbol,
                                    ts_ms=backfill_ts,
                                    sentiment_avg=item.sentiment_avg,
                                    sentiment_pos=item.sentiment_pos,
                                    sentiment_neg=item.sentiment_neg,
                                    news_count=item.news_count,
                                    fetch_ok=item.fetch_ok,
                                )
                            )
                    self._storage.upsert_news_cache(rows)

            # Per-symbol collection
            def _collect_symbol(symbol: str) -> tuple[int, int]:
                err_count = 0
                inserted_total = 0

                funding_res = self._funding.fetch(
                    symbol,
                    "15m",
                    now_ms - 12 * 3_600_000,
                    now_ms,
                )
                prefetched_funding = funding_res.value if not isinstance(funding_res, Err) else None
                if isinstance(funding_res, Err):
                    err_count += 1

                for interval in self._settings.intervals:
                    klines_res = self._klines.fetch_latest(symbol, interval, n=2)
                    if isinstance(klines_res, Err):
                        err_count += 1
                        continue

                    if not klines_res.value:
                        continue

                    inserted = self._storage.upsert_candles(klines_res.value)
                    inserted_total += inserted

                    last_ot = klines_res.value[-1].open_time
                    ms_per = self._settings.interval_ms[interval]
                    raw_oldest = klines_res.value[0].open_time
                    oldest_ot = (raw_oldest // ms_per) * ms_per - ms_per

                    self._enricher.enrich_range(
                        symbol,
                        interval,
                        oldest_ot,
                        last_ot + ms_per,
                        prefetched_funding=prefetched_funding,
                    )

                return inserted_total, err_count

            with ThreadPoolExecutor(max_workers=len(self._settings.symbols)) as executor:
                results = list(executor.map(_collect_symbol, self._settings.symbols))

            candles_inserted = sum(r[0] for r in results)
            errors += sum(r[1] for r in results)

            duration = time.time() - start
            stats = PipelineStats(candles_inserted=candles_inserted, errors=errors, duration_seconds=duration)

            if errors > 0:
                self._dlq.record(
                    {
                        "type": "collect_once",
                        "ts": int(time.time()),
                        "errors": errors,
                        "candles_inserted": candles_inserted,
                    }
                )

            return Ok(stats)
        except Exception as exc:  # noqa: BLE001
            self._dlq.record({"type": "collect_once_exception", "ts": int(time.time()), "error": str(exc)})
            return Err(PipelineError(str(exc), kind="pipeline", retryable=True), source="pipeline")
