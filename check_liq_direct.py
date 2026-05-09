"""
Diagnóstico directo de liquidaciones OKX.

Llama a la API directamente sin abstracciones para ver qué devuelve.

Uso:
    python check_liq_direct.py
    python check_liq_direct.py --interval 1h
    python check_liq_direct.py --interval all          (15m + 1h + 4h)
    python check_liq_direct.py --symbol BTC-USDT-SWAP --interval 4h --raw
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import requests

# ── Configuración ────────────────────────────────────────────────────────────

BASE_URL = "https://www.okx.com"
ENDPOINT = "/api/v5/public/liquidation-orders"

INTERVAL_MS = {
    "15m": 15 * 60 * 1_000,
    "1h":  1  * 60 * 60 * 1_000,
    "4h":  4  * 60 * 60 * 1_000,
}

# symbol_name -> (okx_instId, ct_val)
# ct_val: tamaño de 1 contrato en la moneda base
SYMBOLS: list[tuple[str, str, float]] = [
    ("BTCUSDT",  "BTC-USDT-SWAP",  0.01),
    ("ETHUSDT",  "ETH-USDT-SWAP",  0.1),
    ("SOLUSDT",  "SOL-USDT-SWAP",  1.0),
    ("BNBUSDT",  "BNB-USDT-SWAP",  0.1),
    ("XRPUSDT",  "XRP-USDT-SWAP",  100.0),
    ("ADAUSDT",  "ADA-USDT-SWAP",  100.0),
    ("AVAXUSDT", "AVAX-USDT-SWAP", 1.0),
    ("DOGEUSDT", "DOGE-USDT-SWAP", 1_000.0),
    ("DOTUSDT",  "DOT-USDT-SWAP",  10.0),
    ("LINKUSDT", "LINK-USDT-SWAP", 10.0),
]


# ── Tipos ────────────────────────────────────────────────────────────────────

@dataclass
class LiqRow:
    ts_ms: int
    side: str        # 'buy' | 'sell'  (orden OKX, NO posición)
    pos_side: str    # 'long' | 'short' (posición que fue liquidada)
    bk_px: float
    sz: float        # contratos
    usd_value: float


# ── Helpers ──────────────────────────────────────────────────────────────────

def ts_to_str(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def candle_window(interval: str) -> tuple[int, int]:
    """Devuelve (start_ms, end_ms) de la última vela cerrada."""
    iv = INTERVAL_MS[interval]
    now = int(time.time() * 1_000)
    end_ms = (now // iv) * iv          # inicio de la vela actual = fin de la última cerrada
    start_ms = end_ms - iv
    return start_ms, end_ms


# ── Fetcher ──────────────────────────────────────────────────────────────────

def fetch_liquidations_raw(inst_id: str, after_ms: int | None = None) -> dict:
    """
    Llama a OKX y devuelve el JSON crudo.

    NOTA: state=filled causa 400 en SWAP cuando se combina con instId.
    Sin state, OKX devuelve liquidaciones completadas por defecto.
    """
    # OKX error 50015: SWAP requiere uly o instFamily, no instId solo
    # uly = instId sin el sufijo SWAP: "BTC-USDT-SWAP" -> "BTC-USDT"
    uly = inst_id.rsplit("-", 1)[0]

    params: dict = {
        "instType": "SWAP",
        "uly": uly,
        "state": "filled",   # requerido por OKX desde 2025-05
        "limit": "100",
    }
    if after_ms is not None:
        params["after"] = str(after_ms)

    url = BASE_URL + ENDPOINT
    resp = requests.get(url, params=params, timeout=10)

    if not resp.ok:
        try:
            err_body = resp.json()
        except Exception:
            err_body = resp.text
        raise RuntimeError(
            f"OKX {resp.status_code} para {inst_id}: {err_body}\n"
            f"  URL: {resp.url}"
        )

    data = resp.json()

    # OKX puede devolver 200 con código de error interno
    if data.get("code") != "0":
        raise RuntimeError(
            f"OKX error interno para {inst_id}: code={data.get('code')} msg={data.get('msg')}\n"
            f"  URL: {resp.url}"
        )

    return data


def fetch_window(inst_id: str, ct_val: float, start_ms: int, end_ms: int) -> list[LiqRow]:
    """
    Recoge TODOS los registros de liquidación en [start_ms, end_ms).
    Pagina hacia atrás con el parámetro `after`.

    OKX `after=X` → devuelve datos con ts < X (más antiguos que X).
    Los resultados vienen ordenados de más nuevo a más antiguo.

    NOTAS de paginación:
    - `uly` devuelve todos los contratos de esa moneda (ej: BTC-USDT y BTC-USDC).
      El oldest_ts debe calcularse sobre TODOS los items, no solo el instId filtrado,
      para avanzar el cursor correctamente aunque los datos del instId sean escasos.
    - La condición de parada "< 100 details" debe contar solo los detalles del instId
      pedido, no los de otros contratos mezclados.
    - Para ventanas grandes (1d, 1w) OKX tiene límite de historial (~3 días).
      Se aumenta el límite de páginas y se avisa si se alcanza.
    """
    rows: list[LiqRow] = []
    cursor = end_ms

    MAX_PAGES = 100  # suficiente para cubrir ventanas de hasta 1d con datos densos

    for page in range(MAX_PAGES):
        data = fetch_liquidations_raw(inst_id, after_ms=cursor)
        items: list[dict] = data.get("data", [])
        if not items:
            break

        # oldest_ts sobre TODOS los items de la página (no solo el instId filtrado)
        # → garantiza que el cursor avanza aunque nuestro instId tenga pocos registros
        oldest_ts_page: int | None = None
        target_details_in_page = 0

        for item in items:
            for detail in item.get("details", []):
                try:
                    ts = int(detail["ts"])
                except (KeyError, ValueError, TypeError):
                    continue
                if oldest_ts_page is None or ts < oldest_ts_page:
                    oldest_ts_page = ts

            # Solo procesar y contar detalles del instId pedido
            if item.get("instId") != inst_id:
                continue

            for detail in item.get("details", []):
                try:
                    ts       = int(detail["ts"])
                    bk_px    = float(detail["bkPx"])
                    sz       = float(detail["sz"])
                    side     = detail.get("side", "")
                    pos_side = detail.get("posSide", "")
                except (KeyError, ValueError, TypeError):
                    continue

                target_details_in_page += 1

                if ts >= end_ms or ts < start_ms:
                    continue  # fuera de ventana pero seguimos paginando

                usd = sz * bk_px * ct_val
                rows.append(LiqRow(ts_ms=ts, side=side, pos_side=pos_side,
                                   bk_px=bk_px, sz=sz, usd_value=round(usd, 2)))

        # Parar si ya llegamos al inicio de la ventana
        if oldest_ts_page is not None and oldest_ts_page < start_ms:
            break

        # Parar si OKX no tiene más datos (página incompleta del instId objetivo)
        if target_details_in_page < 100:
            break

        # Avanzar cursor al ts más antiguo de la página - 1ms
        if oldest_ts_page is not None:
            cursor = oldest_ts_page - 1
        else:
            break

    else:
        print(f"  ⚠️  {inst_id}: se alcanzó el límite de {MAX_PAGES} páginas, "
              f"puede que falten datos en ventanas muy largas (OKX limita historial)")

    return rows


# ── Agregación ───────────────────────────────────────────────────────────────

def aggregate(rows: list[LiqRow]) -> dict:
    """
    En OKX la liquidación de un LONG genera una orden SELL.
    La liquidación de un SHORT genera una orden BUY.

    Por tanto:
        longs_liquidados_usd  = suma de side=='sell'
        shorts_liquidados_usd = suma de side=='buy'
    """
    longs_usd  = sum(r.usd_value for r in rows if r.side == "sell")
    shorts_usd = sum(r.usd_value for r in rows if r.side == "buy")
    return {
        # Claves alineadas con candles schema (migrations.py)
        "liq_sell_usd":   round(longs_usd, 2),   # longs liquidados  -> orden SELL
        "liq_buy_usd":    round(shorts_usd, 2),   # shorts liquidados -> orden BUY
        "liq_total_usd":  round(longs_usd + shorts_usd, 2),
        # Alias legibles para el CLI
        "longs_liq_usd":  round(longs_usd, 2),
        "shorts_liq_usd": round(shorts_usd, 2),
        "n_events":       len(rows),
    }


# ── CLI ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Check OKX liquidations directamente")
    parser.add_argument("--symbol",   default=None,  help="BTC-USDT-SWAP (o vacío = todos)")
    parser.add_argument("--interval", default="all",
                        choices=["all", "15m", "1h", "4h"],
                        help="Intervalo a consultar, o 'all' para los tres (default: all)")
    parser.add_argument("--raw",      action="store_true", help="Mostrar filas individuales")
    parser.add_argument("--debug",    action="store_true", help="Mostrar JSON crudo de OKX (1 página)")
    args = parser.parse_args()

    # Filtrar símbolo si se pasó uno
    targets = SYMBOLS
    if args.symbol:
        targets = [(n, s, v) for n, s, v in SYMBOLS if s == args.symbol or n == args.symbol]
        if not targets:
            print(f"Símbolo no encontrado: {args.symbol}")
            return

    intervals = list(INTERVAL_MS.keys()) if args.interval == "all" else [args.interval]

    # --debug: solo primer intervalo y primer símbolo
    if args.debug:
        iv = intervals[0]
        _, end_ms = candle_window(iv)
        name, inst_id, ct_val = targets[0]
        print(f"[DEBUG] JSON crudo para {inst_id} (intervalo {iv}):")
        raw = fetch_liquidations_raw(inst_id, after_ms=end_ms)
        print(json.dumps(raw, indent=2))
        return

    for iv in intervals:
        start_ms, end_ms = candle_window(iv)
        print(f"\n{'='*65}")
        print(f"  Intervalo : {iv}")
        print(f"  Ventana   : {ts_to_str(start_ms)}  →  {ts_to_str(end_ms)}")
        print(f"{'='*65}")

        for name, inst_id, ct_val in targets:
            rows = fetch_window(inst_id, ct_val, start_ms, end_ms)
            agg  = aggregate(rows)

            status = "✅" if agg["n_events"] > 0 else "⬜"
            print(f"{status} {name:<10}  "
                  f"longs_liq={agg['liq_sell_usd']:>14,.2f} USD  "
                  f"shorts_liq={agg['liq_buy_usd']:>14,.2f} USD  "
                  f"total={agg['liq_total_usd']:>14,.2f} USD  "
                  f"(n={agg['n_events']})")

            if args.raw and rows:
                for r in sorted(rows, key=lambda x: x.ts_ms):
                    pos = "LONG→" if r.side == "sell" else "SHORT→"
                    print(f"    {ts_to_str(r.ts_ms)}  {pos:<7} sz={r.sz:>10}  bkPx={r.bk_px:>12,.4f}  usd={r.usd_value:>12,.2f}")


if __name__ == "__main__":
    main()