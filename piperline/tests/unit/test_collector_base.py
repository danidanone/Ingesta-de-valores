from piperline.collectors.base import AbstractCollector
from piperline.config.settings import Settings
from piperline.http.client import HttpClient


class DummyCollector(AbstractCollector[int]):
    name = "dummy"

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int):
        return self._ok([1])


def test_health_check_error() -> None:
    settings = Settings()
    http = HttpClient(settings)
    collector = DummyCollector(settings, http)

    collector._err("boom", retryable=True)
    status = collector.health_check()
    assert status.ok is False
    assert "boom" in status.details
