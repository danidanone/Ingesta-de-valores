"""Enrichment logic with ASOF joins and batch updates."""
from __future__ import annotations

import logging
from bisect import bisect_right

from ..config.settings import Settings
from ..core.types import CandleUpdate, FundingRatePoint, LongShortRatioPoint, OpenInterestPoint, LiquidationRecord
from ..core.result import Err
from ..core.protocols import Storage
from ..observability.metrics import MetricsRegistry
from ..http.client import HttpClient
from .binance import FundingCollector, LSRatioCollector
from .bybit import OpenInterestCollector
from .okx import LiquidationsCollector, aggregate_liquidations

log = logging.getLogger(__name__)


def asof_left_join(sorted_ts: list[int], target: int) -> int | None:
    """Return the greatest timestamp <= target (LEFT JOIN ASOF)."""

    idx = bisect_right(sorted_ts, target) - 1
    if idx < 0:
        return None
    return sorted_ts[idx]


class Enricher:
    """Enrich candles with funding, L/S, OI, F&G, global metrics, liq, and news."""

    def __init__(
        self,
        settings: Settings,
        storage: Storage,
        funding: FundingCollector,
        ls_ratio: LSRatioCollector,
        open_interest: OpenInterestCollector,
        liquidations: LiquidationsCollector,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._funding = funding
        self._ls_ratio = ls_ratio
        self._open_interest = open_interest
        self._liquidations = liquidations
        self._metrics = metrics or MetricsRegistry()

    def enrich_range(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
        *,
        prefetched_funding: list[FundingRatePoint] | None = None,
    ) -> dict[str, int]:
        stats = {"funding": 0, "oi": 0, "ls": 0, "fg": 0, "global": 0, "liq": 0, "news": 0}

        lookback_funding = 12 * 3_600_000
        funding_points = prefetched_funding
        if funding_points is None:
            res = self._funding.fetch(symbol, interval, start_ms - lookback_funding, end_ms)
            funding_points = res.value if not isinstance(res, Err) else []

        funding_map = {p.ts_ms: p.funding_rate for p in funding_points or []}
        funding_ts = sorted(funding_map.keys())

        ls_res = self._ls_ratio.fetch(symbol, interval, start_ms, end_ms)
        ls_points = ls_res.value if not isinstance(ls_res, Err) else []
        ls_ratio_map = {p.ts_ms: p.ratio for p in ls_points}
        long_pct_map = {p.ts_ms: p.long_pct for p in ls_points}
        short_pct_map = {p.ts_ms: p.short_pct for p in ls_points}
        ls_ts = sorted(ls_ratio_map.keys())

        oi_res = self._open_interest.fetch(symbol, interval, start_ms, end_ms)
        oi_points = oi_res.value if not isinstance(oi_res, Err) else []
        oi_map = {p.ts_ms: p.open_interest for p in oi_points}
        oi_ts = sorted(oi_map.keys())

        interval_ms_val = self._settings.interval_ms.get(interval, 0)
        liq_by_candle: dict[int, list[LiquidationRecord]] = {}
        if interval_ms_val:
            liq_start = start_ms - interval_ms_val
            liq_end = end_ms + interval_ms_val * 2
            liq_res = self._liquidations.fetch(symbol, interval, liq_start, liq_end)
            liq_points = liq_res.value if not isinstance(liq_res, Err) else []
            for rec in liq_points:
                bucket = (rec.ts_ms // interval_ms_val) * interval_ms_val
                liq_by_candle.setdefault(bucket, []).append(rec)

        fg_rows = self._storage.get_fear_greed_cache(start_ms, end_ms)
        if not fg_rows:
            three_days = 3 * 24 * 3_600_000
            fg_rows = self._storage.get_fear_greed_cache(start_ms - three_days, end_ms + three_days)
        fg_val_map = {ts: val for ts, val, _ in fg_rows}
        fg_label_map = {ts: lbl for ts, _, lbl in fg_rows}
        fg_ts = sorted(fg_val_map.keys())

        global_rows = self._storage.get_global_metrics_range(start_ms - 24 * 3_600_000, end_ms)
        global_ts = [r["fetched_at"] for r in global_rows]
        global_map = {r["fetched_at"]: r for r in global_rows}

        news_lookback_ms = self._settings.max_gap_hours * 3_600_000
        news_rows = self._storage.get_news_cache_range(symbol, start_ms - news_lookback_ms, end_ms)
        news_avg_map = {ts: avg for ts, avg, _, _, _, _ in news_rows}
        news_pos_map = {ts: pos for ts, _, pos, _, _, _ in news_rows}
        news_neg_map = {ts: neg for ts, _, _, neg, _, _ in news_rows}
        news_count_map = {ts: cnt for ts, _, _, _, cnt, _ in news_rows}
        news_ts = sorted(news_avg_map.keys())

        candles_in_range = self._storage.get_candles_range(symbol, interval, start_ms, end_ms)
        if not candles_in_range:
            return stats

        updates: list[CandleUpdate] = []

        for candle in candles_in_range:
            ot = candle["open_time"]
            fields: dict[str, object] = {}

            if funding_ts:
                nearest = asof_left_join(funding_ts, ot)
                if nearest is not None:
                    fields["funding_rate"] = funding_map[nearest]
                    stats["funding"] += 1

            if ls_ts:
                nearest = asof_left_join(ls_ts, ot)
                if nearest is not None:
                    fields["ls_ratio"] = ls_ratio_map[nearest]
                    fields["long_pct"] = long_pct_map[nearest]
                    fields["short_pct"] = short_pct_map[nearest]
                    stats["ls"] += 1

            if oi_ts:
                nearest = asof_left_join(oi_ts, ot)
                if nearest is not None:
                    fields["open_interest"] = oi_map[nearest]
                    stats["oi"] += 1

            if fg_ts:
                nearest = asof_left_join(fg_ts, ot)
                if nearest is not None:
                    fields["fear_greed"] = fg_val_map[nearest]
                    fields["fear_greed_label"] = fg_label_map[nearest]
                    stats["fg"] += 1

            if global_ts:
                nearest = asof_left_join(global_ts, ot)
                if nearest is not None:
                    g = global_map[nearest]
                    fields["btc_dominance_pct"] = g.get("btc_dominance_pct")
                    fields["eth_dominance_pct"] = g.get("eth_dominance_pct")
                    fields["total_market_cap_usd"] = g.get("total_market_cap_usd")
                    fields["total_volume_24h_usd"] = g.get("total_volume_24h_usd")
                    fields["mcap_change_24h_pct"] = g.get("mcap_change_24h_pct")
                    stats["global"] += 1

            if liq_by_candle and interval_ms_val:
                bucket = (ot // interval_ms_val) * interval_ms_val
                liq_agg = aggregate_liquidations(liq_by_candle.get(bucket, []))
                if liq_agg["liq_total_usd"] is not None:
                    fields.update(liq_agg)
                    stats["liq"] += 1

            if news_ts:
                nearest = asof_left_join(news_ts, ot)
                if nearest is not None:
                    cnt = news_count_map.get(nearest)
                    if cnt is not None and cnt > 0:
                        fields["news_count"] = cnt
                        fields["news_sentiment_avg"] = news_avg_map.get(nearest)
                        fields["news_sentiment_pos"] = news_pos_map.get(nearest)
                        fields["news_sentiment_neg"] = news_neg_map.get(nearest)
                    elif cnt == 0:
                        if candle.get("news_count") is None:
                            fields["news_count"] = 0
                    stats["news"] += 1

            if fields:
                updates.append(CandleUpdate(symbol=symbol, interval=interval, open_time=ot, **fields))

        if updates:
            self._storage.batch_update_sentiment(updates)

        total = len(candles_in_range)
        if total > 0:
            for key, count in stats.items():
                self._metrics.gauge(
                    "enrich_coverage_pct",
                    (count / total) * 100.0,
                    {"symbol": symbol, "interval": interval, "field": key},
                )

        return stats


_default_enricher: Enricher | None = None


def _get_default_enricher() -> Enricher:
    global _default_enricher
    if _default_enricher is None:
        from ..storage.duckdb_store import DuckDBStore
        from ..config.settings import Settings
        from ..observability.metrics import MetricsRegistry
        from ..http.client import HttpClient
        from .binance import FundingCollector, LSRatioCollector
        from .bybit import OpenInterestCollector
        from .okx import LiquidationsCollector

        settings = Settings()
        settings.ensure_paths()
        metrics = MetricsRegistry()
        http = HttpClient(settings, metrics)
        storage = DuckDBStore(settings)
        storage.init()
        enricher = Enricher(
            settings=settings,
            storage=storage,
            funding=FundingCollector(settings, http, metrics),
            ls_ratio=LSRatioCollector(settings, http, metrics),
            open_interest=OpenInterestCollector(settings, http, metrics),
            liquidations=LiquidationsCollector(settings, http, settings.symbol_specs, metrics),
            metrics=metrics,
        )
        _default_enricher = enricher
    return _default_enricher


def enrich_range(
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    prefetched_funding: list[FundingRatePoint] | None = None,
) -> dict[str, int]:
    """Compatibility wrapper around Enricher.enrich_range."""

    enricher = _get_default_enricher()
    return enricher.enrich_range(
        symbol=symbol,
        interval=interval,
        start_ms=start_ms,
        end_ms=end_ms,
        prefetched_funding=prefetched_funding,
    )
