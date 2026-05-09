"""Diagnostics for the refactored pipeline."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone

import duckdb

from .config.settings import Settings
from .http.client import HttpClient
from .observability.health import build_health_report
from .observability.metrics import MetricsRegistry
from .storage.duckdb_store import DuckDBStore
from .collectors.binance import KlinesCollector, FundingCollector, LSRatioCollector
from .collectors.bybit import OpenInterestCollector
from .collectors.okx import LiquidationsCollector
from .collectors.alternative_me import FearGreedCollector
from .collectors.coinpaprika import GlobalMetricsCollector
from .collectors.news import NewsCollector


def ts_to_utc(ms: int | None) -> str:
    if ms is None:
        return "-"
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def section(title: str) -> None:
    print("\n" + "-" * 72)
    print(title)
    print("-" * 72)


def run_health(settings: Settings) -> None:
    metrics = MetricsRegistry()
    http = HttpClient(settings, metrics)
    storage = DuckDBStore(settings)

    sources = [
        KlinesCollector(settings, http, metrics),
        FundingCollector(settings, http, metrics),
        LSRatioCollector(settings, http, metrics),
        OpenInterestCollector(settings, http, metrics),
        LiquidationsCollector(settings, http, settings.symbol_specs, metrics),
        FearGreedCollector(settings, http, metrics),
        GlobalMetricsCollector(settings, http, metrics),
        NewsCollector(settings, http, metrics),
    ]

    report = build_health_report(storage, sources)
    section("Health report")
    for status in report.statuses:
        flag = "OK" if status.ok else "FAIL"
        print(f"{status.name:22} {flag:5} {status.details}")


def run_summary(settings: Settings, symbol: str | None, interval: str | None) -> None:
    section("DB summary")
    conn = duckdb.connect(str(settings.db_path), read_only=True)

    symbols = [symbol] if symbol else settings.symbols
    intervals = [interval] if interval else settings.intervals

    header = f"{'SYMBOL':<12} {'INT':<5} {'ROWS':>7}  {'FROM':<20} {'TO':<20}  {'FUND':>5} {'LS':>5} {'OI':>5} {'FG':>5} {'GLOB':>5} {'NEWS':>5} {'LIQ':>5}"
    print(header)
    print("-" * len(header))

    for sym in symbols:
        for ivl in intervals:
            row = conn.execute(
                """
                SELECT COUNT(*),
                       MIN(open_time), MAX(open_time),
                       AVG(CASE WHEN funding_rate IS NOT NULL THEN 1.0 ELSE 0.0 END) * 100,
                       AVG(CASE WHEN ls_ratio IS NOT NULL THEN 1.0 ELSE 0.0 END) * 100,
                       AVG(CASE WHEN open_interest IS NOT NULL THEN 1.0 ELSE 0.0 END) * 100,
                       AVG(CASE WHEN fear_greed IS NOT NULL THEN 1.0 ELSE 0.0 END) * 100,
                       AVG(CASE WHEN btc_dominance_pct IS NOT NULL THEN 1.0 ELSE 0.0 END) * 100,
                       AVG(CASE WHEN news_count IS NOT NULL THEN 1.0 ELSE 0.0 END) * 100,
                       AVG(CASE WHEN liq_total_usd IS NOT NULL THEN 1.0 ELSE 0.0 END) * 100
                FROM candles WHERE symbol = ? AND interval = ?
                """,
                [sym, ivl],
            ).fetchone()

            cnt, mn, mx, fund, ls, oi, fg, glob, news, liq = row
            if cnt == 0:
                print(f"{sym:<12} {ivl:<5} {cnt:>7}  -                  -                  -     -     -     -     -     -     -")
                continue
            print(
                f"{sym:<12} {ivl:<5} {cnt:>7}  {ts_to_utc(mn):<20} {ts_to_utc(mx):<20}  "
                f"{fund:5.1f} {ls:5.1f} {oi:5.1f} {fg:5.1f} {glob:5.1f} {news:5.1f} {liq:5.1f}"
            )

    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline diagnostics")
    parser.add_argument("--symbol", help="Filter by symbol")
    parser.add_argument("--interval", help="Filter by interval")
    args = parser.parse_args()

    settings = Settings()
    settings.ensure_paths()

    run_health(settings)
    run_summary(settings, args.symbol, args.interval)


if __name__ == "__main__":
    main()
