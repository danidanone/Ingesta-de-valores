from piperline.core.types import CandleUpdate, HealthStatus


def test_candle_update_to_update_dict() -> None:
    update = CandleUpdate(
        symbol="BTCUSDT",
        interval="15m",
        open_time=1,
        funding_rate=0.001,
        news_count=None,
        liq_total_usd=5.0,
    )
    data = update.to_update_dict()
    assert data == {"funding_rate": 0.001, "liq_total_usd": 5.0}


def test_health_status_defaults() -> None:
    status = HealthStatus(name="x", ok=True)
    assert status.ok is True
    assert status.details == ""
