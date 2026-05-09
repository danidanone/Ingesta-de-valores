"""Scheduler utilities for running the pipeline."""
from __future__ import annotations

import logging
import signal
import time

from ..config.settings import Settings
from ..core.result import Err
from ..observability.metrics import MetricsRegistry
from .gap_filler import GapFiller
from .pipeline import Pipeline, DeadLetterQueue

log = logging.getLogger(__name__)


class Scheduler:
    """Run pipeline at fixed intervals with graceful shutdown."""

    def __init__(
        self,
        settings: Settings,
        pipeline: Pipeline,
        gap_filler: GapFiller,
        metrics: MetricsRegistry | None = None,
        dlq: DeadLetterQueue | None = None,
    ) -> None:
        self._settings = settings
        self._pipeline = pipeline
        self._gap_filler = gap_filler
        self._metrics = metrics or MetricsRegistry()
        self._dlq = dlq or DeadLetterQueue(settings.dead_letter_path)
        self._shutdown = {"requested": False}

    def _seconds_until_next_close(self) -> float:
        now_s = time.time()
        interval_s = self._settings.collect_interval_minutes * 60
        return interval_s - (now_s % interval_s) + 5

    def _handle_shutdown(self, signum, _frame) -> None:  # type: ignore[override]
        sig_name = signal.Signals(signum).name
        log.info("Signal %s received, shutting down.", sig_name)
        self._shutdown["requested"] = True

    def run_forever(self) -> None:
        signal.signal(signal.SIGTERM, self._handle_shutdown)
        signal.signal(signal.SIGINT, self._handle_shutdown)

        self._gap_filler.fill_all_gaps()
        total_rounds = 0

        while not self._shutdown["requested"]:
            wait = self._seconds_until_next_close()
            deadline = time.time() + wait
            while time.time() < deadline and not self._shutdown["requested"]:
                time.sleep(min(1.0, deadline - time.time()))

            if self._shutdown["requested"]:
                break

            total_rounds += 1
            start = time.time()
            result = self._pipeline.collect_once()
            duration = time.time() - start

            if duration > self._settings.watchdog_timeout_seconds:
                self._dlq.record(
                    {
                        "type": "watchdog",
                        "ts": int(time.time()),
                        "duration": duration,
                        "round": total_rounds,
                    }
                )

            if isinstance(result, Err):
                self._dlq.record(
                    {
                        "type": "collect_once_error",
                        "ts": int(time.time()),
                        "round": total_rounds,
                        "error": str(result.error),
                    }
                )
                time.sleep(30)
                continue

            stats = result.value
            log.info(
                "Round %d completed in %.1fs | candles=%d | errors=%d",
                total_rounds,
                stats.duration_seconds,
                stats.candles_inserted,
                stats.errors,
            )

    def run_once(self) -> None:
        self._gap_filler.fill_all_gaps()
        result = self._pipeline.collect_once()
        if isinstance(result, Err):
            log.error("Single run failed: %s", result.error)
        else:
            stats = result.value
            log.info(
                "Single run completed in %.1fs | candles=%d | errors=%d",
                stats.duration_seconds,
                stats.candles_inserted,
                stats.errors,
            )
