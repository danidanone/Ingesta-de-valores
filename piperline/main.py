"""Entry point for the refactored pipeline."""
from __future__ import annotations

import argparse
import logging

from .config.settings import Settings
from .http.client import HttpClient
from .observability.metrics import MetricsRegistry
from .storage.duckdb_store import DuckDBStore
from .collectors.binance import KlinesCollector, FundingCollector, LSRatioCollector
from .collectors.bybit import OpenInterestCollector
from .collectors.okx import LiquidationsCollector
from .collectors.alternative_me import FearGreedCollector
from .collectors.coinpaprika import GlobalMetricsCollector
from .collectors.news import NewsCollector
from .collectors.enricher import Enricher
from .orchestrator.pipeline import Pipeline, DeadLetterQueue
from .orchestrator.gap_filler import GapFiller
from .orchestrator.scheduler import Scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    datefmt="%H:%M:%S",
)


def build_scheduler() -> tuple[Scheduler, DuckDBStore]:
    settings = Settings()
    settings.ensure_paths()

    metrics = MetricsRegistry()
    http = HttpClient(settings, metrics)
    storage = DuckDBStore(settings)
    storage.init()

    klines = KlinesCollector(settings, http, metrics)
    funding = FundingCollector(settings, http, metrics)
    ls_ratio = LSRatioCollector(settings, http, metrics)
    open_interest = OpenInterestCollector(settings, http, metrics)
    liquidations = LiquidationsCollector(settings, http, settings.symbol_specs, metrics)
    fear_greed = FearGreedCollector(settings, http, metrics)
    global_metrics = GlobalMetricsCollector(settings, http, metrics)
    news = NewsCollector(settings, http, metrics)

    enricher = Enricher(
        settings=settings,
        storage=storage,
        funding=funding,
        ls_ratio=ls_ratio,
        open_interest=open_interest,
        liquidations=liquidations,
        metrics=metrics,
    )

    dlq = DeadLetterQueue(settings.dead_letter_path)
    pipeline = Pipeline(
        settings=settings,
        storage=storage,
        klines=klines,
        funding=funding,
        ls_ratio=ls_ratio,
        open_interest=open_interest,
        fear_greed=fear_greed,
        global_metrics=global_metrics,
        news=news,
        enricher=enricher,
        metrics=metrics,
        dlq=dlq,
    )

    gap_filler = GapFiller(
        settings=settings,
        storage=storage,
        klines=klines,
        funding=funding,
        fear_greed=fear_greed,
        global_metrics=global_metrics,
        enricher=enricher,
        metrics=metrics,
    )

    scheduler = Scheduler(
        settings=settings,
        pipeline=pipeline,
        gap_filler=gap_filler,
        metrics=metrics,
        dlq=dlq,
    )

    return scheduler, storage


def main() -> None:
    parser = argparse.ArgumentParser(description="Crypto data pipeline")
    parser.add_argument("--once", action="store_true", help="Run a single collection cycle")
    args = parser.parse_args()

    scheduler, storage = build_scheduler()
    try:
        if args.once:
            scheduler.run_once()
        else:
            scheduler.run_forever()
    finally:
        storage.close()


if __name__ == "__main__":
    main()
