"""
okx_liquidations.py
-------------------
Consulta las liquidaciones de la última vela de 15m, 1h y 4h
para cada par definido en OKX_CT_VAL y exporta un Excel formateado.

Requisitos:
    pip install requests openpyxl
"""

import time
import requests
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from datetime import datetime, timezone

# ─────────────────────────── CONFIG ───────────────────────────
OKX_CT_VAL: dict[str, float] = {
    "BTC-USDT-SWAP" : 0.01,
    "ETH-USDT-SWAP" : 0.1,
    "SOL-USDT-SWAP" : 1.0,
    "BNB-USDT-SWAP" : 0.1,
    "XRP-USDT-SWAP" : 100.0,
    "ADA-USDT-SWAP" : 100.0,
    "AVAX-USDT-SWAP": 1.0,
    "DOGE-USDT-SWAP": 1000.0,
    "DOT-USDT-SWAP" : 10.0,
    "LINK-USDT-SWAP": 10.0,
}

TIMEFRAMES = {
    "15m": 15 * 60,
    "1h" : 60 * 60,
    "4h" : 4 * 60 * 60,
}

BASE_URL = "https://www.okx.com"

# ─────────────────────────── API ──────────────────────────────

def get_candle_window(bar_seconds: int) -> tuple[int, int]:
    """Devuelve (ts_inicio_ms, ts_fin_ms) de la última vela cerrada."""
    now_ms = int(time.time() * 1000)
    bar_ms = bar_seconds * 1000
    candle_open_ms = (now_ms // bar_ms - 1) * bar_ms
    candle_close_ms = candle_open_ms + bar_ms
    return candle_open_ms, candle_close_ms


def fetch_liquidations(inst_id: str, bar_seconds: int) -> dict:
    """
    Obtiene liquidaciones filled para inst_id dentro de la última vela cerrada.
    El endpoint /public/liquidation-orders de OKX:
      - Requiere instType=SWAP (sin instId para búsqueda global, o con uly/instFamily)
      - NO acepta state=filled como param — devuelve siempre filled
      - Paginación: parámetro "before" (ms) para traer registros anteriores a ese ts
    Retorna: {"longs_usdt": float, "shorts_usdt": float, "count": int}
    """
    start_ms, end_ms = get_candle_window(bar_seconds)
    longs  = 0.0
    shorts = 0.0
    count  = 0
    ct_val = OKX_CT_VAL[inst_id]

    # OKX requiere "uly" (underlying) — NO acepta instId en este endpoint
    # "BTC-USDT-SWAP" → uly = "BTC-USDT"
    uly = inst_id.replace("-SWAP", "")
    before_ts: str | None = None

    while True:
        params: dict = {
            "instType": "SWAP",
            "uly"     : uly,
            "state"   : "filled",
            "limit"   : "100",
        }
        if before_ts:
            params["before"] = before_ts

        try:
            resp = requests.get(
                f"{BASE_URL}/api/v5/public/liquidation-orders",
                params=params,
                timeout=15,
            )
            # Mostrar body en error para debug
            if not resp.ok:
                print(f"  [HTTP {resp.status_code}] {inst_id} — {resp.text[:200]}")
                break
            data = resp.json()
        except Exception as e:
            print(f"  [ERROR] {inst_id} — {e}")
            break

        if data.get("code") != "0":
            print(f"  [API ERROR] {inst_id}: code={data.get('code')} msg={data.get('msg')}")
            break

        entries = data.get("data", [])
        if not entries:
            break

        # Cada entry tiene: instId, posSide, details:[{bkLoss, bkPx, ccy, posSide, side, sz, ts}]
        stop_pagination = False
        oldest_ts_in_batch = None

        for entry in entries:
            # uly puede devolver varios instId — filtramos solo el que nos interesa
            if entry.get("instId") != inst_id:
                continue
            for order in entry.get("details", []):
                ts = int(order.get("ts", 0))
                if oldest_ts_in_batch is None or ts < oldest_ts_in_batch:
                    oldest_ts_in_batch = ts

                # Fuera del rango de la vela: pasado
                if ts < start_ms:
                    stop_pagination = True
                    continue
                # Más reciente que el cierre de vela: ignorar (vela no cerrada aún)
                if ts >= end_ms:
                    continue

                sz_contracts = float(order.get("sz", 0))
                bk_px        = float(order.get("bkPx", 0))
                side         = order.get("side", "")   # "buy" = cierre long liq | "sell" = cierre short liq
                notional     = sz_contracts * ct_val * bk_px

                count += 1
                if side == "buy":
                    longs += notional
                else:
                    shorts += notional

        if stop_pagination or oldest_ts_in_batch is None:
            break

        # Paginar hacia atrás: before = ts más antiguo del batch actual
        if oldest_ts_in_batch <= start_ms:
            break
        before_ts = str(oldest_ts_in_batch)
        time.sleep(0.05)

    return {"longs_usdt": longs, "shorts_usdt": shorts, "count": count}


# ─────────────────────────── EXCEL ────────────────────────────

COLOR_HEADER  = "1A1A2E"   # azul oscuro
COLOR_SUBHEAD = "16213E"
COLOR_LONG    = "1B4332"   # verde oscuro
COLOR_SHORT   = "7B2D00"   # rojo oscuro
COLOR_ROW_A   = "F8F9FA"
COLOR_ROW_B   = "FFFFFF"

def make_border():
    thin = Side(style="thin", color="CCCCCC")
    return Border(left=thin, right=thin, top=thin, bottom=thin)


def header_cell(ws, row, col, value, bg=COLOR_HEADER, bold=True, font_color="FFFFFF", size=11):
    c = ws.cell(row=row, column=col, value=value)
    c.font      = Font(bold=bold, color=font_color, size=size, name="Arial")
    c.fill      = PatternFill("solid", start_color=bg)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border    = make_border()
    return c


def data_cell(ws, row, col, value, bg=COLOR_ROW_A, number_format=None, bold=False, color="000000"):
    c = ws.cell(row=row, column=col, value=value)
    c.font      = Font(name="Arial", size=10, bold=bold, color=color)
    c.fill      = PatternFill("solid", start_color=bg)
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.border    = make_border()
    if number_format:
        c.number_format = number_format
    return c


def build_excel(results: list[dict], output_path: str):
    wb = openpyxl.Workbook()

    # ── Hoja principal ──────────────────────────────────────────
    ws = wb.active
    ws.title = "Liquidaciones OKX"
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "A4"

    # Título
    ws.merge_cells("A1:H1")
    title_cell = ws["A1"]
    title_cell.value     = f"Liquidaciones OKX — Generado: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
    title_cell.font      = Font(bold=True, size=13, color="FFFFFF", name="Arial")
    title_cell.fill      = PatternFill("solid", start_color=COLOR_HEADER)
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # Cabecera
    headers = ["Símbolo", "Timeframe", "Longs Liq (USDT)", "Shorts Liq (USDT)",
               "Total Liq (USDT)", "Long %", "Short %", "Órdenes"]
    ws.row_dimensions[2].height = 5   # spacer
    ws.row_dimensions[3].height = 30
    for ci, h in enumerate(headers, 1):
        header_cell(ws, 3, ci, h, bg=COLOR_SUBHEAD)

    # Datos
    row = 4
    for r in results:
        bg = COLOR_ROW_A if row % 2 == 0 else COLOR_ROW_B
        total = r["longs_usdt"] + r["shorts_usdt"]
        long_pct  = r["longs_usdt"]  / total if total else 0
        short_pct = r["shorts_usdt"] / total if total else 0

        data_cell(ws, row, 1, r["symbol"],    bg=bg, bold=True)
        data_cell(ws, row, 2, r["timeframe"], bg=bg)
        data_cell(ws, row, 3, r["longs_usdt"],  bg=bg, number_format='#,##0.00', color="2ECC71" if r["longs_usdt"]  > 0 else "000000")
        data_cell(ws, row, 4, r["shorts_usdt"], bg=bg, number_format='#,##0.00', color="E74C3C" if r["shorts_usdt"] > 0 else "000000")
        data_cell(ws, row, 5, total,            bg=bg, number_format='#,##0.00', bold=True)
        data_cell(ws, row, 6, long_pct,         bg=bg, number_format='0.0%', color="2ECC71")
        data_cell(ws, row, 7, short_pct,        bg=bg, number_format='0.0%', color="E74C3C")
        data_cell(ws, row, 8, r["count"],       bg=bg)
        ws.row_dimensions[row].height = 18
        row += 1

    # Anchos de columna
    col_widths = [18, 10, 20, 21, 20, 9, 10, 10]
    for i, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # ── Hoja resumen por símbolo ────────────────────────────────
    ws2 = wb.create_sheet("Resumen por Símbolo")
    ws2.sheet_view.showGridLines = False

    ws2.merge_cells("A1:G1")
    c = ws2["A1"]
    c.value     = "Resumen de Liquidaciones — Suma de todos los Timeframes"
    c.font      = Font(bold=True, size=12, color="FFFFFF", name="Arial")
    c.fill      = PatternFill("solid", start_color=COLOR_HEADER)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws2.row_dimensions[1].height = 26

    hdrs2 = ["Símbolo", "Longs Total (USDT)", "Shorts Total (USDT)",
             "Total (USDT)", "Long %", "Short %", "Timeframes"]
    ws2.row_dimensions[2].height = 28
    for ci, h in enumerate(hdrs2, 1):
        header_cell(ws2, 2, ci, h, bg=COLOR_SUBHEAD)

    # Agrupar por símbolo
    from collections import defaultdict
    by_sym: dict[str, dict] = defaultdict(lambda: {"longs": 0.0, "shorts": 0.0, "count": 0, "tfs": []})
    for r in results:
        by_sym[r["symbol"]]["longs"]  += r["longs_usdt"]
        by_sym[r["symbol"]]["shorts"] += r["shorts_usdt"]
        by_sym[r["symbol"]]["count"]  += r["count"]
        by_sym[r["symbol"]]["tfs"].append(r["timeframe"])

    r2 = 3
    for sym, vals in by_sym.items():
        bg = COLOR_ROW_A if r2 % 2 == 0 else COLOR_ROW_B
        total = vals["longs"] + vals["shorts"]
        lp = vals["longs"]  / total if total else 0
        sp = vals["shorts"] / total if total else 0
        data_cell(ws2, r2, 1, sym,  bg=bg, bold=True)
        data_cell(ws2, r2, 2, vals["longs"],  bg=bg, number_format='#,##0.00', color="2ECC71")
        data_cell(ws2, r2, 3, vals["shorts"], bg=bg, number_format='#,##0.00', color="E74C3C")
        data_cell(ws2, r2, 4, total,          bg=bg, number_format='#,##0.00', bold=True)
        data_cell(ws2, r2, 5, lp, bg=bg, number_format='0.0%', color="2ECC71")
        data_cell(ws2, r2, 6, sp, bg=bg, number_format='0.0%', color="E74C3C")
        data_cell(ws2, r2, 7, " | ".join(vals["tfs"]), bg=bg)
        ws2.row_dimensions[r2].height = 18
        r2 += 1

    for i, w in enumerate([18, 20, 21, 18, 9, 10, 18], 1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    wb.save(output_path)
    print(f"\n✅ Excel guardado en: {output_path}")


# ─────────────────────────── MAIN ─────────────────────────────

def main():
    symbols = list(OKX_CT_VAL.keys())
    tf_list = list(TIMEFRAMES.items())          # [("15m", 900), ("1h", 3600), ...]

    print(f"Consultando liquidaciones OKX para {len(symbols)} pares × {len(tf_list)} timeframes…\n")

    results = []
    for sym in symbols:
        for tf_name, tf_secs in tf_list:
            print(f"  → {sym:20s} [{tf_name}]", end=" ", flush=True)
            data = fetch_liquidations(sym, tf_secs)
            row = {
                "symbol"     : sym.replace("-USDT-SWAP", ""),
                "timeframe"  : tf_name,
                "longs_usdt" : data["longs_usdt"],
                "shorts_usdt": data["shorts_usdt"],
                "count"      : data["count"],
            }
            results.append(row)
            print(f"Longs: ${data['longs_usdt']:>12,.2f}  Shorts: ${data['shorts_usdt']:>12,.2f}  ({data['count']} órdenes)")
            time.sleep(0.15)   # respetar rate-limit de OKX

    ts = datetime.now().strftime("%Y%m%d_%H%M")
    output_file = f"okx_liquidations_{ts}.xlsx"
    build_excel(results, output_file)


if __name__ == "__main__":
    main()