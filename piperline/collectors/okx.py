"""OKX collectors."""
from __future__ import annotations

from typing import Any

from ..core.types import LiquidationRecord
from ..core.result import Err, Result
from ..core.exceptions import CollectorError
from ..config.settings import Settings
from ..config.symbols import SymbolSpec
from ..http.client import HttpClient
from ..observability.metrics import MetricsRegistry
from .base import AbstractCollector


class LiquidationsCollector(AbstractCollector[LiquidationRecord]):
    """OKX v5 liquidation collector."""

    name = "okx_liquidations"

    def __init__(
        self,
        settings: Settings,
        http: HttpClient,
        symbol_specs: list[SymbolSpec],
        metrics: MetricsRegistry | None = None,
    ) -> None:
        super().__init__(settings, http, metrics)
        self._symbol_map = {spec.symbol: spec for spec in symbol_specs}

    def fetch(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> Result[list[LiquidationRecord], CollectorError]:
        spec = self._symbol_map.get(symbol)
        if not spec:
            return self._ok([])

        # uly = instId sin el sufijo "-SWAP": "BTC-USDT-SWAP" -> "BTC-USDT"
        # OKX error 50015: SWAP requiere uly o instFamily, no instId solo.
        # OKX error 50014: state es obligatorio para este endpoint.
        uly = spec.okx_symbol.rsplit("-", 1)[0]

        cursor = end_ms
        results: list[LiquidationRecord] = []

        MAX_PAGES = 100
        for _ in range(MAX_PAGES):
            params = {
                "instType": "SWAP",
                "uly": uly,
                "state": "filled",
                "after": cursor,
                "limit": 100,
            }
            resp = self._http.get_json(self._settings.endpoints.okx_liquidations, params, label=f"okx_liq_{symbol}")
            if isinstance(resp, Err):
                return self._err(str(resp.error), retryable=resp.error.retryable)

            data = resp.value
            if not data or not isinstance(data, dict):
                break

            items = data.get("data", [])
            if not items:
                break

            # oldest_ts sobre TODOS los items de la página (no solo el instId filtrado)
            # → garantiza que el cursor avanza aunque nuestro instId tenga pocos registros
            all_ts_page = [
                int(d["ts"])
                for item in items
                for d in item.get("details", [])
                if "ts" in d
            ]
            if not all_ts_page:
                break
            oldest_ts = min(all_ts_page)

            batch, reached_start = self._parse_batch(data, spec, start_ms, end_ms)
            results.extend(batch)

            if reached_start or oldest_ts <= start_ms:
                break

            # Contar detalles solo del instId objetivo para decidir si hay más páginas
            target_details = sum(
                len(item.get("details", []))
                for item in items
                if item.get("instId") == spec.okx_symbol
            )
            if target_details < 100:
                break

            cursor = oldest_ts - 1

        return self._ok(results)

    def _parse_batch(
        self,
        data: Any,
        spec: SymbolSpec,
        start_ms: int,
        end_ms: int,
    ) -> tuple[list[LiquidationRecord], bool]:
        records: list[LiquidationRecord] = []
        reached_start = False

        if not data or not isinstance(data, dict):
            return records, True

        items = data.get("data", [])
        if not items:
            return records, True

        for item in items:
            if item.get("instId") != spec.okx_symbol:
                continue
            for detail in item.get("details", []):
                try:
                    ts = int(detail["ts"])
                    bk_px = float(detail["bkPx"])
                    sz = float(detail["sz"])
                    side = detail["side"]
                except (KeyError, TypeError, ValueError):
                    continue

                if ts < start_ms:
                    reached_start = True
                    continue
                if ts > end_ms:
                    continue

                usd_value = sz * bk_px * spec.okx_ct_val
                records.append(LiquidationRecord(ts_ms=ts, side=side, usd_value=round(usd_value, 4)))

        return records, reached_start


def aggregate_liquidations(records: list[LiquidationRecord]) -> dict[str, float | None]:
    """Aggregate liquidation records into buy/sell/total totals."""

    if not records:
        return {"liq_buy_usd": None, "liq_sell_usd": None, "liq_total_usd": None}

    buy_usd = sum(r.usd_value for r in records if r.side == "buy")
    sell_usd = sum(r.usd_value for r in records if r.side == "sell")

    return {
        "liq_buy_usd": round(buy_usd, 2),
        "liq_sell_usd": round(sell_usd, 2),
        "liq_total_usd": round(buy_usd + sell_usd, 2),
    }