"""HTTP client with rate limiting, retries, jitter, and circuit breaker."""
from __future__ import annotations

import random
import threading
import time
from collections import defaultdict
from typing import Any
from urllib.parse import urlparse

import requests

from ..config.settings import Settings, BucketConfig
from ..core.exceptions import HttpError
from ..core.result import Err, Ok, Result
from ..observability.metrics import MetricsRegistry

JsonValue = dict[str, Any] | list[Any]


class HttpClient:
    """Shared HTTP client with domain-level controls."""

    def __init__(self, settings: Settings, metrics: MetricsRegistry | None = None) -> None:
        self._settings = settings
        self._metrics = metrics or MetricsRegistry()
        self._buckets: dict[str, dict[str, Any]] = {}
        self._buckets_lock = threading.Lock()
        self._failures: dict[str, int] = defaultdict(int)
        self._open_until: dict[str, float] = defaultdict(float)

        self._session = requests.Session()
        self._session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
            }
        )

    def _domain(self, url: str) -> str:
        return urlparse(url).netloc

    def _bucket_config(self, domain: str) -> BucketConfig:
        return self._settings.http_bucket_config.get(domain, BucketConfig(capacity=10, refill_rate=2.0))

    def _get_bucket(self, domain: str) -> dict[str, Any]:
        with self._buckets_lock:
            if domain not in self._buckets:
                cfg = self._bucket_config(domain)
                self._buckets[domain] = {
                    "tokens": float(cfg.capacity),
                    "capacity": float(cfg.capacity),
                    "refill_rate": float(cfg.refill_rate),
                    "last_refill": time.monotonic(),
                    "lock": threading.Lock(),
                }
            return self._buckets[domain]

    def _acquire_token(self, domain: str) -> None:
        bucket = self._get_bucket(domain)
        while True:
            with bucket["lock"]:
                now = time.monotonic()
                elapsed = now - bucket["last_refill"]
                bucket["tokens"] = min(
                    bucket["capacity"], bucket["tokens"] + elapsed * bucket["refill_rate"]
                )
                bucket["last_refill"] = now
                if bucket["tokens"] >= 1.0:
                    bucket["tokens"] -= 1.0
                    return
                wait = (1.0 - bucket["tokens"]) / bucket["refill_rate"]
            time.sleep(wait)

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        label: str = "",
    ) -> Result[JsonValue, HttpError]:
        """GET JSON with retries and jitter, returns Result."""

        domain = self._domain(url)
        tag = label or url

        if time.time() < self._open_until[domain]:
            wait = int(self._open_until[domain] - time.time())
            return Err(
                HttpError(
                    f"Circuit open for {domain} ({wait}s remaining)",
                    status_code=None,
                    retryable=True,
                ),
                source="http",
            )

        max_retries = self._settings.max_retries
        for attempt in range(1, max_retries + 1):
            self._acquire_token(domain)
            start = time.monotonic()
            try:
                resp = self._session.get(
                    url,
                    params=params,
                    timeout=timeout or self._settings.request_timeout_seconds,
                )
                latency = time.monotonic() - start
                self._metrics.observe("http_latency_seconds", latency, {"domain": domain, "label": tag})

                used_weight = resp.headers.get("X-MBX-USED-WEIGHT-1M")
                if used_weight and int(used_weight) > 800:
                    bucket = self._get_bucket(domain)
                    with bucket["lock"]:
                        bucket["tokens"] = 0.0

                if resp.status_code == 429:
                    retry_after = int(resp.headers.get("Retry-After", "60"))
                    time.sleep(retry_after)
                    continue

                if resp.status_code == 418:
                    ban_duration = int(resp.headers.get("Retry-After", "600"))
                    self._open_until[domain] = time.time() + ban_duration
                    return Err(
                        HttpError(
                            f"IP banned by {domain}",
                            status_code=418,
                            retryable=True,
                        ),
                        source="http",
                    )

                if resp.status_code >= 500:
                    raise requests.HTTPError(f"HTTP {resp.status_code}")

                if resp.status_code >= 400:
                    return Err(
                        HttpError(
                            f"HTTP {resp.status_code} for {tag}",
                            status_code=resp.status_code,
                            retryable=False,
                        ),
                        source="http",
                    )

                self._failures[domain] = 0
                self._metrics.increment("http_success_total", 1, {"domain": domain, "label": tag})
                return Ok(resp.json())

            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
                delay = self._settings.retry_backoff * (2 ** (attempt - 1)) + random.uniform(
                    0, self._settings.retry_backoff
                )
                self._metrics.increment("http_errors_total", 1, {"domain": domain, "label": tag})
                time.sleep(delay)
                if attempt == max_retries:
                    break
                continue
            except Exception as exc:  # noqa: BLE001
                return Err(
                    HttpError(str(exc), status_code=None, retryable=False),
                    source="http",
                )

        self._failures[domain] += 1
        if self._failures[domain] >= self._settings.http_circuit_threshold:
            self._open_until[domain] = time.time() + self._settings.http_circuit_cooldown_seconds
        return Err(
            HttpError(
                f"Retries exhausted for {tag}",
                status_code=None,
                retryable=True,
            ),
            source="http",
        )
