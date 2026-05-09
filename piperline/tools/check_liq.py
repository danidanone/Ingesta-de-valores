"""Check liquidations from DuckDB and OKX live fetch."""
from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone

import duckdb

from piperline.config.settings import Settings
from piperline.http.client import HttpClient
from piperline.collectors.okx import LiquidationsCollector, aggregate_liquidations
from piperline.observability.metrics import MetricsRegistry
from piperline.core.result import Err


def _ts_str(ms: int | None) -> str:
    if ms is None:
        return "-"
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def check_db(symbol: str, interval: str, limit: int) -> None:
    settings = Settings()
    settings.ensure_paths()
    con = duckdb.connect(str(settings.db_path), read_only=True)

    total, with_liq = con.execute(
        """
        SELECT COUNT(*),
               SUM(CASE WHEN liq_total_usd IS NOT NULL THEN 1 ELSE 0 END)
        FROM candles WHERE symbol = ? AND interval = ?
        """,
        [symbol, interval],
    ).fetchone()

    rows = con.execute(
        """
        SELECT open_time, liq_buy_usd, liq_sell_usd, liq_total_usd
        FROM candles
        WHERE symbol = ? AND interval = ?
        ORDER BY open_time DESC
        LIMIT ?
        """,
        [symbol, interval, limit],
    ).fetchall()

    con.close()

    print(f"DB coverage: {with_liq or 0}/{total} rows with liq_total_usd")
    for row in rows:
        print((_ts_str(row[0]), row[1], row[2], row[3]))


def check_live(symbol: str, interval: str) -> None:
    settings = Settings()
    settings.ensure_paths()
    metrics = MetricsRegistry()
    http = HttpClient(settings, metrics)
    collector = LiquidationsCollector(settings, http, settings.symbol_specs, metrics)

    interval_ms = settings.interval_ms[interval]
    now_ms = int(time.time() * 1000)
    end_ms = (now_ms // interval_ms) * interval_ms
    start_ms = end_ms - interval_ms

    res = collector.fetch(symbol, interval, start_ms, end_ms)
    if isinstance(res, Err):
        print(f"OKX error: {res.error}")
        return

    records = res.value
    agg = aggregate_liquidations(records)
    print(f"OKX live {symbol} {interval}: records={len(records)}")
    print(agg)


def main() -> None:
    parser = argparse.ArgumentParser(description="Check liquidation coverage")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--interval", default="15m")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--live", action="store_true", help="Fetch last closed candle from OKX")
    args = parser.parse_args()

    check_db(args.symbol, args.interval, args.limit)
    if args.live:
        check_live(args.symbol, args.interval)


if __name__ == "__main__":
    main()
