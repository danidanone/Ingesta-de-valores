"""Health report helpers."""
from __future__ import annotations

import time
from dataclasses import dataclass

from ..core.types import HealthStatus
from ..core.protocols import DataSource, Storage


@dataclass(frozen=True)
class HealthReport:
    checked_at: float
    statuses: list[HealthStatus]

    def ok(self) -> bool:
        return all(status.ok for status in self.statuses)


def build_health_report(storage: Storage, sources: list[DataSource]) -> HealthReport:
    statuses: list[HealthStatus] = []

    try:
        storage_ok = storage.ping()
        statuses.append(HealthStatus(name="storage", ok=storage_ok, details="duckdb"))
    except Exception as exc:  # noqa: BLE001
        statuses.append(HealthStatus(name="storage", ok=False, details=str(exc)))

    for source in sources:
        try:
            statuses.append(source.health_check())
        except Exception as exc:  # noqa: BLE001
            statuses.append(HealthStatus(name=source.name, ok=False, details=str(exc)))

    return HealthReport(checked_at=time.time(), statuses=statuses)
