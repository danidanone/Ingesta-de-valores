"""Shared test fixtures for the refactored pipeline."""
from __future__ import annotations

from pathlib import Path

import pytest

from piperline.config.settings import Settings
from piperline.core.types import Candle
from piperline.storage.duckdb_store import DuckDBStore


@pytest.fixture(scope="session")
def sample_candles() -> list[Candle]:
    """Return a small set of BTCUSDT 15m candles."""

    base_time = 1_700_000_000_000
    interval_ms = 15 * 60 * 1000
    candles: list[Candle] = []

    for i in range(5):
        open_price = 43_000.0 + i * 100
        close_price = open_price + 50 + i * 10
        return_pct = round((close_price - open_price) / open_price * 100, 6)
        candles.append(
            Candle(
                symbol="BTCUSDT",
                interval="15m",
                open_time=base_time + i * interval_ms,
                open=open_price,
                high=max(open_price, close_price) + 200,
                low=min(open_price, close_price) - 100,
                close=close_price,
                volume=100.0 + i * 10,
                close_time=base_time + (i + 1) * interval_ms - 1,
                quote_volume=4_300_000.0 + i * 10_000,
                trades=50 + i * 5,
                taker_buy_vol=50.0 + i * 5,
                return_pct=return_pct,
            )
        )

    return candles


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings with a temp DuckDB path."""

    return Settings(db_path=tmp_path / "test.duckdb")


@pytest.fixture
def duckdb_store(settings: Settings) -> DuckDBStore:
    """Initialized DuckDB store backed by a temp file."""

    store = DuckDBStore(settings)
    store.init()
    return store