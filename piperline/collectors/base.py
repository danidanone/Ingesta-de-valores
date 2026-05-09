"""Base collector classes."""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from ..config.settings import Settings
from ..core.exceptions import CollectorError
from ..core.result import Err, Ok, Result
from ..core.types import HealthStatus
from ..http.client import HttpClient
from ..observability.metrics import MetricsRegistry

T = TypeVar("T")


class AbstractCollector(ABC, Generic[T]):
    """Shared behavior for collectors."""

    name: str

    def __init__(
        self,
        settings: Settings,
        http: HttpClient,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._http = http
        self._metrics = metrics or MetricsRegistry()
        self._last_error: str | None = None
        self._last_error_at: float | None = None

    @abstractmethod
    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[T], CollectorError]:
        """Fetch data for a symbol and interval."""

    def _ok(self, value: list[T]) -> Result[list[T], CollectorError]:
        return Ok(value)

    def _err(
        self,
        message: str,
        *,
        retryable: bool = False,
        details: dict | None = None,
    ) -> Result[list[T], CollectorError]:
        self._last_error = message
        self._last_error_at = time.time()
        return Err(
            CollectorError(message, source=self.name, retryable=retryable, details=details),
            source=self.name,
        )

    def health_check(self) -> HealthStatus:
        if self._last_error is None:
            return HealthStatus(name=self.name, ok=True, details="ok")
        age = time.time() - (self._last_error_at or time.time())
        return HealthStatus(
            name=self.name,
            ok=False,
            details=f"last_error={self._last_error} age_s={age:.0f}",
        )
