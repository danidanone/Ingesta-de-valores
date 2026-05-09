"""DuckDB schema definitions and migrations."""
from __future__ import annotations

from typing import Iterable

import duckdb

CANDLES_COLUMNS: list[tuple[str, str]] = [
    ("symbol", "VARCHAR NOT NULL"),
    ("interval", "VARCHAR NOT NULL"),
    ("open_time", "BIGINT NOT NULL"),
    ("open", "DOUBLE"),
    ("high", "DOUBLE"),
    ("low", "DOUBLE"),
    ("close", "DOUBLE"),
    ("volume", "DOUBLE"),
    ("close_time", "BIGINT"),
    ("quote_volume", "DOUBLE"),
    ("trades", "INTEGER"),
    ("taker_buy_vol", "DOUBLE"),
    ("return_pct", "DOUBLE"),
    ("funding_rate", "DOUBLE"),
    ("open_interest", "DOUBLE"),
    ("ls_ratio", "DOUBLE"),
    ("long_pct", "DOUBLE"),
    ("short_pct", "DOUBLE"),
    ("fear_greed", "INTEGER"),
    ("fear_greed_label", "VARCHAR"),
    ("btc_dominance_pct", "DOUBLE"),
    ("eth_dominance_pct", "DOUBLE"),
    ("total_market_cap_usd", "DOUBLE"),
    ("total_volume_24h_usd", "DOUBLE"),
    ("mcap_change_24h_pct", "DOUBLE"),
    ("news_sentiment_avg", "DOUBLE"),
    ("news_sentiment_pos", "INTEGER"),
    ("news_sentiment_neg", "INTEGER"),
    ("news_count", "INTEGER"),
    ("liq_buy_usd", "DOUBLE"),
    ("liq_sell_usd", "DOUBLE"),
    ("liq_total_usd", "DOUBLE"),
]

GLOBAL_METRICS_COLUMNS: list[tuple[str, str]] = [
    ("fetched_at", "BIGINT NOT NULL"),
    ("btc_dominance_pct", "DOUBLE"),
    ("eth_dominance_pct", "DOUBLE"),
    ("total_market_cap_usd", "DOUBLE"),
    ("total_volume_24h_usd", "DOUBLE"),
    ("mcap_change_24h_pct", "DOUBLE"),
]

FEAR_GREED_COLUMNS: list[tuple[str, str]] = [
    ("ts_ms", "BIGINT NOT NULL"),
    ("value", "INTEGER NOT NULL"),
    ("label", "VARCHAR NOT NULL"),
]

NEWS_CACHE_COLUMNS: list[tuple[str, str]] = [
    ("symbol", "VARCHAR NOT NULL"),
    ("ts_ms", "BIGINT NOT NULL"),
    ("sentiment_avg", "DOUBLE"),
    ("sentiment_pos", "INTEGER"),
    ("sentiment_neg", "INTEGER"),
    ("news_count", "INTEGER"),
    ("fetch_ok", "BOOLEAN NOT NULL"),
]


def ensure_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Create tables and run migrations."""

    _create_tables(conn)
    _migrate_columns(conn, "candles", CANDLES_COLUMNS)
    _migrate_columns(conn, "global_metrics", GLOBAL_METRICS_COLUMNS)
    _migrate_columns(conn, "fear_greed_cache", FEAR_GREED_COLUMNS)
    _migrate_columns(conn, "news_cache", NEWS_CACHE_COLUMNS)


def _create_tables(conn: duckdb.DuckDBPyConnection) -> None:
    candles_ddl = ",\n    ".join(f"{name} {typ}" for name, typ in CANDLES_COLUMNS)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS candles (
            {candles_ddl},
            PRIMARY KEY (symbol, interval, open_time)
        )
        """
    )

    gm_ddl = ",\n    ".join(f"{name} {typ}" for name, typ in GLOBAL_METRICS_COLUMNS)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS global_metrics (
            {gm_ddl},
            PRIMARY KEY (fetched_at)
        )
        """
    )

    fg_ddl = ",\n    ".join(f"{name} {typ}" for name, typ in FEAR_GREED_COLUMNS)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS fear_greed_cache (
            {fg_ddl},
            PRIMARY KEY (ts_ms)
        )
        """
    )

    nc_ddl = ",\n    ".join(f"{name} {typ}" for name, typ in NEWS_CACHE_COLUMNS)
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS news_cache (
            {nc_ddl},
            PRIMARY KEY (symbol, ts_ms)
        )
        """
    )


def _migrate_columns(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    columns: Iterable[tuple[str, str]],
) -> None:
    existing = {
        row[0].lower()
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
            [table],
        ).fetchall()
    }
    for col_name, col_type in columns:
        if col_name.lower() in existing:
            continue
        base_type = col_type.split()[0]
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {base_type}")
