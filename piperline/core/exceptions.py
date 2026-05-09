"""Custom exception hierarchy for the pipeline."""
from __future__ import annotations

from typing import Any


class PipelineError(Exception):
    """Base error for pipeline failures."""

    def __init__(
        self,
        message: str,
        *,
        kind: str = "pipeline",
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.retryable = retryable
        self.details = details or {}

    def __str__(self) -> str:
        return f"{self.kind}: {self.message}"


class CollectorError(PipelineError):
    """Error raised by data collectors."""

    def __init__(
        self,
        message: str,
        *,
        source: str,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, kind="collector", retryable=retryable, details=details)
        self.source = source


class HttpError(PipelineError):
    """HTTP error wrapper."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, kind="http", retryable=retryable, details=details)
        self.status_code = status_code


class DataValidationError(PipelineError):
    """Raised when data validation fails."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, kind="validation", retryable=False, details=details)


class StorageError(PipelineError):
    """Storage access or persistence error."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message, kind="storage", retryable=retryable)


class ConfigError(PipelineError):
    """Configuration error."""

    def __init__(self, message: str) -> None:
        super().__init__(message, kind="config", retryable=False)


class SchedulerError(PipelineError):
    """Scheduler or timing error."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message, kind="scheduler", retryable=retryable)


class EnrichmentError(PipelineError):
    """Enrichment failure."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message, kind="enrichment", retryable=retryable)
