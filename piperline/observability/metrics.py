"""In-memory metrics registry."""
from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass


@dataclass
class TimingStats:
    count: int
    total: float
    min: float
    max: float


class MetricsRegistry:
    """Simple in-memory metrics collector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, int] = defaultdict(int)
        self._gauges: dict[str, float] = {}
        self._timings: dict[str, TimingStats] = {}

    def _key(self, name: str, tags: dict[str, str] | None) -> str:
        if not tags:
            return name
        parts = ",".join(f"{k}={v}" for k, v in sorted(tags.items()))
        return f"{name}|{parts}"

    def increment(self, name: str, value: int = 1, tags: dict[str, str] | None = None) -> None:
        key = self._key(name, tags)
        with self._lock:
            self._counters[key] += value

    def gauge(self, name: str, value: float, tags: dict[str, str] | None = None) -> None:
        key = self._key(name, tags)
        with self._lock:
            self._gauges[key] = value

    def observe(self, name: str, value: float, tags: dict[str, str] | None = None) -> None:
        key = self._key(name, tags)
        with self._lock:
            if key not in self._timings:
                self._timings[key] = TimingStats(count=1, total=value, min=value, max=value)
                return
            stats = self._timings[key]
            stats.count += 1
            stats.total += value
            stats.min = min(stats.min, value)
            stats.max = max(stats.max, value)

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "counters": dict(self._counters),
                "gauges": dict(self._gauges),
                "timings": {k: stats.__dict__.copy() for k, stats in self._timings.items()},
            }
