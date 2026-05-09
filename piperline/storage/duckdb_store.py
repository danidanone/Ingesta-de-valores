"""DuckDB storage implementation."""
from __future__ import annotations

import threading
from contextlib import contextmanager

import duckdb

from ..config.settings import Settings
from ..core.types import Candle, CandleUpdate, FearGreedPoint, GlobalMetrics, NewsSentiment
from .base import StorageBase
from .migrations import (
    CANDLES_COLUMNS,
    FEAR_GREED_COLUMNS,
    GLOBAL_METRICS_COLUMNS,
    NEWS_CACHE_COLUMNS,
    ensure_schema,
)


class DuckDBStore(StorageBase):
    """DuckDB-backed storage with thread-safe writes."""

    def __init__(self, settings: Settings) -> None:
        self._db_path = settings.db_path
        self._conn: duckdb.DuckDBPyConnection | None = None
        self._lock = threading.Lock()
        self._thread_local = threading.local()
        self._worker_conns: set[duckdb.DuckDBPyConnection] = set()
        self._worker_conns_lock = threading.Lock()

    def _get_conn(self) -> duckdb.DuckDBPyConnection:
        if hasattr(self._thread_local, "conn") and self._thread_local.conn is not None:
            return self._thread_local.conn

        if threading.current_thread() is threading.main_thread():
            if self._conn is None:
                self._conn = duckdb.connect(str(self._db_path))
            return self._conn

        self._thread_local.conn = duckdb.connect(str(self._db_path))
        with self._worker_conns_lock:
            self._worker_conns.add(self._thread_local.conn)
        return self._thread_local.conn

    @contextmanager
    def transaction(self) -> duckdb.DuckDBPyConnection:
        with self._lock:
            conn = self._get_conn()
            conn.execute("BEGIN TRANSACTION")
            try:
                yield conn
                conn.execute("COMMIT")
            except Exception:  # noqa: BLE001
                conn.execute("ROLLBACK")
                raise

    def init(self) -> None:
        conn = self._get_conn()
        ensure_schema(conn)

    def ping(self) -> bool:
        try:
            conn = self._get_conn()
            conn.execute("SELECT 1").fetchone()
            return True
        except Exception:  # noqa: BLE001
            return False

    def upsert_candles(self, candles: list[Candle]) -> int:
        if not candles:
            return 0

        base_cols = [
            "symbol",
            "interval",
            "open_time",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "close_time",
            "quote_volume",
            "trades",
            "taker_buy_vol",
            "return_pct",
        ]

        placeholders = ", ".join(["?"] * len(base_cols))
        col_list = ", ".join(base_cols)
        update_set = ", ".join(
            f"{c} = EXCLUDED.{c}"
            for c in base_cols
            if c not in ("symbol", "interval", "open_time")
        )
        sql = (
            f"INSERT INTO candles ({col_list}) VALUES ({placeholders}) "
            f"ON CONFLICT (symbol, interval, open_time) DO UPDATE SET {update_set}"
        )

        with self._lock:
            conn = self._get_conn()
            conn.executemany(sql, [[getattr(c, col) for col in base_cols] for c in candles])
        return len(candles)

    def batch_update_sentiment(self, updates: list[CandleUpdate]) -> int:
        if not updates:
            return 0

        grouped: dict[tuple[str, ...], list[tuple[CandleUpdate, dict[str, object]]]] = {}
        for update in updates:
            fields = update.to_update_dict()
            if not fields:
                continue
            key = tuple(sorted(fields.keys()))
            grouped.setdefault(key, []).append((update, fields))

        total = 0
        with self.transaction() as conn:
            for key, group in grouped.items():
                set_clause = ", ".join(f"{k} = ?" for k in key)
                sql = (
                    f"UPDATE candles SET {set_clause} "
                    "WHERE symbol = ? AND interval = ? AND open_time = ?"
                )
                values = []
                for update, fields in group:
                    row = [fields[k] for k in key] + [update.symbol, update.interval, update.open_time]
                    values.append(row)
                conn.executemany(sql, values)
                total += len(group)
        return total

    def upsert_global_metrics(self, snapshots: list[GlobalMetrics]) -> None:
        if not snapshots:
            return
        cols = [c for c, _ in GLOBAL_METRICS_COLUMNS]
        placeholders = ", ".join(["?"] * len(cols))
        col_list = ", ".join(cols)

        with self._lock:
            conn = self._get_conn()
            conn.executemany(
                f"INSERT OR REPLACE INTO global_metrics ({col_list}) VALUES ({placeholders})",
                [[getattr(s, col) for col in cols] for s in snapshots],
            )

    def upsert_fear_greed_cache(self, rows: list[FearGreedPoint]) -> None:
        if not rows:
            return
        with self._lock:
            conn = self._get_conn()
            conn.executemany(
                "INSERT OR REPLACE INTO fear_greed_cache (ts_ms, value, label) VALUES (?, ?, ?)",
                [(r.ts_ms, r.value, r.label) for r in rows],
            )

    def upsert_news_cache(self, rows: list[NewsSentiment]) -> None:
        if not rows:
            return
        cols = [c for c, _ in NEWS_CACHE_COLUMNS]
        placeholders = ", ".join(["?"] * len(cols))
        col_list = ", ".join(cols)

        with self._lock:
            conn = self._get_conn()
            conn.executemany(
                f"INSERT OR REPLACE INTO news_cache ({col_list}) VALUES ({placeholders})",
                [[getattr(r, col) for col in cols] for r in rows],
            )

    def get_last_open_time(self, symbol: str, interval: str) -> int | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT MAX(open_time) FROM candles WHERE symbol = ? AND interval = ?",
            [symbol, interval],
        ).fetchone()
        return row[0] if row and row[0] is not None else None

    def get_candles_range(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> list[dict]:
        conn = self._get_conn()
        cursor = conn.execute(
            """
            SELECT * FROM candles
            WHERE symbol = ? AND interval = ?
              AND open_time >= ? AND open_time <= ?
            ORDER BY open_time ASC
            """,
            [symbol, interval, start_ms, end_ms],
        )
        col_names = [desc[0] for desc in cursor.description]
        rows = cursor.fetchall()
        return [dict(zip(col_names, row)) for row in rows]

    def get_global_metrics_range(self, start_ms: int, end_ms: int) -> list[dict]:
        conn = self._get_conn()
        cursor = conn.execute(
            """
            SELECT * FROM global_metrics
            WHERE fetched_at >= ? AND fetched_at <= ?
            ORDER BY fetched_at ASC
            """,
            [start_ms, end_ms],
        )
        col_names = [desc[0] for desc in cursor.description]
        rows = cursor.fetchall()
        return [dict(zip(col_names, row)) for row in rows]

    def get_fear_greed_cache(self, start_ms: int, end_ms: int) -> list[tuple[int, int, str]]:
        conn = self._get_conn()
        rows = conn.execute(
            """
            SELECT ts_ms, value, label FROM fear_greed_cache
            WHERE ts_ms >= ? AND ts_ms <= ?
            ORDER BY ts_ms ASC
            """,
            [start_ms, end_ms],
        ).fetchall()
        return rows or []

    def count_fear_greed_cache(self) -> int:
        conn = self._get_conn()
        row = conn.execute("SELECT COUNT(*) FROM fear_greed_cache").fetchone()
        return row[0] if row else 0

    def get_oldest_fear_greed_ts(self) -> int | None:
        conn = self._get_conn()
        row = conn.execute("SELECT MIN(ts_ms) FROM fear_greed_cache").fetchone()
        return row[0] if row and row[0] is not None else None

    def get_news_cache_range(
        self, symbol: str, start_ms: int, end_ms: int
    ) -> list[tuple[int, float | None, int | None, int | None, int | None, bool]]:
        conn = self._get_conn()
        rows = conn.execute(
            """
            SELECT ts_ms, sentiment_avg, sentiment_pos, sentiment_neg, news_count, fetch_ok
            FROM news_cache
            WHERE symbol = ? AND ts_ms >= ? AND ts_ms <= ? AND fetch_ok = TRUE
            ORDER BY ts_ms ASC
            """,
            [symbol, start_ms, end_ms],
        ).fetchall()
        return rows or []

    def count_all_candles(self) -> int:
        conn = self._get_conn()
        row = conn.execute("SELECT COUNT(*) FROM candles").fetchone()
        return row[0] if row else 0

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:  # noqa: BLE001
                    pass
                self._conn = None

        tl_conn = getattr(self._thread_local, "conn", None)
        if tl_conn is not None:
            try:
                tl_conn.close()
            except Exception:  # noqa: BLE001
                pass
            self._thread_local.conn = None

        with self._worker_conns_lock:
            for wconn in list(self._worker_conns):
                try:
                    wconn.close()
                except Exception:  # noqa: BLE001
                    pass
            self._worker_conns.clear()
