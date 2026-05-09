# piperline

Refactored crypto data pipeline for real-time ML. The pipeline collects OHLCV, funding, long/short ratio, open interest, fear/greed, global metrics, liquidations, and news sentiment, then enriches candles and stores them in DuckDB.

## Quick start

```bash
pip install -r piperline/requirements.txt

# Run continuously
python -m piperline.main

# Single cycle (debug)
python -m piperline.main --once

# Diagnostics
python -m piperline.diagnostico
```

## Architecture

```
piperline/
  config/
    settings.py
    symbols.py
  core/
    result.py
    protocols.py
    types.py
    exceptions.py
  http/
    client.py
  collectors/
    base.py
    binance.py
    bybit.py
    okx.py
    alternative_me.py
    coinpaprika.py
    news.py
    enricher.py
  storage/
    base.py
    duckdb_store.py
    migrations.py
  orchestrator/
    pipeline.py
    gap_filler.py
    scheduler.py
  observability/
    metrics.py
    health.py
  main.py
  diagnostico.py
```

## Configuration

All settings are validated at startup using Pydantic. Edit defaults in `config/settings.py` or provide overrides via `.env` in the `piperline/` directory.

Key settings:
- `symbols`, `intervals`
- `collect_interval_minutes`
- `db_path`
- `enable_news`, `news_window_minutes`
- `request_timeout_seconds`, `max_retries`, `retry_backoff`

## Health checks

`diagnostico.py` uses `observability/health.py` to run basic health checks and prints a DB summary.

## Tests

```bash
pytest -m unit
```
