# Migración Completa a OKX API v5

Migrar todos los collectors de datos de mercado de Binance/Bybit a OKX API v5.

## Resultado de la investigación exhaustiva de OKX API v5

Revisé TODOS los endpoints disponibles en OKX. Aquí el mapa completo de lo que nos sirve:

### Endpoints que usaremos

| # | Collector | Endpoint OKX | Reemplaza | Datos |
|---|-----------|-------------|-----------|-------|
| 1 | Klines | `/api/v5/market/history-candles` | Binance klines | OHLCV, volCcyQuote, confirm |
| 2 | Klines latest | `/api/v5/market/candles` | Binance klines latest | Últimas N velas |
| 3 | Funding | `/api/v5/public/funding-rate-history` | Binance funding | fundingRate, fundingTime |
| 4 | L/S Ratio | `/api/v5/rubik/stat/contracts/long-short-account-ratio-contract` | Binance ls_ratio | ts, longRatio, shortRatio |
| 5 | Open Interest | `/api/v5/public/open-interest-history` | Bybit OI | ts, oi, oiCcy |
| 6 | Liquidations | `/api/v5/public/liquidation-orders` | Ya existente ✅ | details, side, sz, bkPx |
| 7 | **Taker Volume** 🆕 | `/api/v5/rubik/stat/taker-volume-contract` | — | **buyVol, sellVol** |

### Sobre `trades` y `taker_buy_vol`

> [!IMPORTANT]
> **`taker_buy_vol` → RECUPERABLE** ✅ via `/api/v5/rubik/stat/taker-volume-contract`
> - Params: `instId` (ej: `BTC-USDT-SWAP`), `period` (5m/1H/4H), `begin`, `end`
> - Response: `[[ts, buyVol, sellVol], ...]`
> - `taker_buy_vol = buyVol`, y de bonus tenemos `taker_sell_vol`
> - Se enriquece vía ASOF join igual que funding/OI/LS

> [!WARNING]
> **`trades` (número de trades por vela) → NO DISPONIBLE** ❌
> - OKX NO tiene un endpoint que devuelva trade count agregado por candlestick
> - `/api/v5/market/history-trades` devuelve trades individuales (tick-level, max 100 por request) — impracticable para agregar miles de trades por vela
> - **Decisión**: Se setea `trades = 0`. Si tu modelo ML lo necesita, se puede eliminar la columna del feature set.

### Endpoints adicionales que NO incluyo (pero existen por si los necesitas en el futuro)

| Endpoint | Datos | Por qué no lo incluyo ahora |
|----------|-------|-----------------------------|
| `/api/v5/rubik/stat/contracts/open-interest-volume` | OI + Volume combinados por `ccy` | Ya tenemos OI y volume por separado |
| `/api/v5/rubik/stat/contracts/long-short-position-ratio-contract-top-trader` | L/S ratio de top traders | Señal adicional, pero no estaba en el pipeline original |
| `/api/v5/rubik/stat/margin/loan-ratio` | Margin lending ratio | Feature nuevo, no era parte del pipeline |
| `/api/v5/rubik/stat/taker-volume` | Taker volume por `ccy` (spot+swap) | Ya usamos la versión `-contract` con `instId` |
| `/api/v5/market/platform-24-volume` | Volumen total de la plataforma | No relevante para per-symbol ML |

---

## Proposed Changes

### OKX Collectors Subpackage

`collectors/okx.py` → `collectors/okx/` subpaquete con **8 archivos**:

---

#### [NEW] [\_\_init\_\_.py](file:///f:/TradingBotML/piperline/collectors/okx/__init__.py)
Re-exporta: `OKXKlinesCollector`, `OKXFundingCollector`, `OKXLSRatioCollector`, `OKXOpenInterestCollector`, `OKXTakerVolumeCollector`, `LiquidationsCollector`, `aggregate_liquidations`.

#### [NEW] [base.py](file:///f:/TradingBotML/piperline/collectors/okx/base.py)
`OKXBaseCollector(AbstractCollector[T])`:
- `_spec(symbol)` → busca `SymbolSpec` por `symbol`
- `_uly(okx_symbol)` → `"BTC-USDT-SWAP"` → `"BTC-USDT"`
- `_bar(interval)` → `{"15m":"15m", "1h":"1H", "4h":"4H"}`
- Constructor: `symbol_specs: list[SymbolSpec]` → `_symbol_map`

#### [NEW] [klines.py](file:///f:/TradingBotML/piperline/collectors/okx/klines.py)
`OKXKlinesCollector(OKXBaseCollector[Candle])`:
- `name = "okx_klines"`
- History: `GET /api/v5/market/history-candles`, limit=300
- Latest: `GET /api/v5/market/candles`, limit=300
- Response: `[ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]`
- Solo `confirm == "1"`
- `close_time = open_time + interval_ms - 1`
- `quote_volume = volCcyQuote`
- `trades = 0` (no disponible en OKX)
- `taker_buy_vol = 0.0` (se enriquece después via TakerVolumeCollector)
- `_validate_candle()` portado de Binance

#### [NEW] [funding.py](file:///f:/TradingBotML/piperline/collectors/okx/funding.py)
`OKXFundingCollector(OKXBaseCollector[FundingRatePoint])`:
- `name = "okx_funding"`
- `GET /api/v5/public/funding-rate-history`
- Params: `instId`, `before`, `after`, `limit=100`
- Parsea `{fundingTime, fundingRate}`
- Validación: `-0.0075 <= rate <= 0.0075`

#### [NEW] [ls_ratio.py](file:///f:/TradingBotML/piperline/collectors/okx/ls_ratio.py)
`OKXLSRatioCollector(OKXBaseCollector[LongShortRatioPoint])`:
- `name = "okx_ls_ratio"`
- `GET /api/v5/rubik/stat/contracts/long-short-account-ratio-contract`
- Params: `instId`, `period`, `begin`, `end`, `limit=100`
- Response: `[[ts, longRatio, shortRatio], ...]`
- `_derive_long_short_pct(ratio)` portado de Binance

#### [NEW] [open_interest.py](file:///f:/TradingBotML/piperline/collectors/okx/open_interest.py)
`OKXOpenInterestCollector(OKXBaseCollector[OpenInterestPoint])`:
- `name = "okx_open_interest"`
- `GET /api/v5/public/open-interest-history`
- Params: `instId`, `period`, `before`, `after`, `limit=100`
- Response: `[{ts, oi, oiCcy}]`

#### [NEW] [taker_volume.py](file:///f:/TradingBotML/piperline/collectors/okx/taker_volume.py) 🆕
`OKXTakerVolumeCollector(OKXBaseCollector[TakerVolumePoint])`:
- `name = "okx_taker_volume"`
- `GET /api/v5/rubik/stat/taker-volume-contract`
- Params: `instId`, `period` (5m/1H/4H), `begin`, `end`
- Response: `[[ts, buyVol, sellVol], ...]`
- Devuelve `list[TakerVolumePoint]`
- Se usa en enricher para poblar `taker_buy_vol` vía ASOF join

#### [NEW] [liquidations.py](file:///f:/TradingBotML/piperline/collectors/okx/liquidations.py)
Mover `LiquidationsCollector` actual. Hereda de `OKXBaseCollector`. Paginación se mantiene tal cual.

#### [NEW] [aggregators.py](file:///f:/TradingBotML/piperline/collectors/okx/aggregators.py)
Mover `aggregate_liquidations()` aquí.

#### [DELETE] [okx.py](file:///f:/TradingBotML/piperline/collectors/okx.py)
#### [DELETE] [binance.py](file:///f:/TradingBotML/piperline/collectors/binance.py)
#### [DELETE] [bybit.py](file:///f:/TradingBotML/piperline/collectors/bybit.py)

---

### Core Types

#### [MODIFY] [types.py](file:///f:/TradingBotML/piperline/core/types.py)
- Añadir nuevo dataclass:
```python
@dataclass(frozen=True)
class TakerVolumePoint:
    ts_ms: int
    buy_vol: float
    sell_vol: float
```
- Añadir a `CandleUpdate`: `news_specificity: float | None = None`, `volume_anomaly: float | None = None`

---

### Config

#### [MODIFY] [settings.py](file:///f:/TradingBotML/piperline/config/settings.py)
**Endpoints**:
```python
class Endpoints(BaseModel):
    okx_klines: str = "https://www.okx.com/api/v5/market/history-candles"
    okx_klines_latest: str = "https://www.okx.com/api/v5/market/candles"
    okx_funding: str = "https://www.okx.com/api/v5/public/funding-rate-history"
    okx_ls_ratio: str = "https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio-contract"
    okx_oi: str = "https://www.okx.com/api/v5/public/open-interest-history"
    okx_taker_volume: str = "https://www.okx.com/api/v5/rubik/stat/taker-volume-contract"
    okx_liquidations: str = "https://www.okx.com/api/v5/public/liquidation-orders"
    fear_greed: str = "https://api.alternative.me/fng/"
    paprika_global: str = "https://api.coinpaprika.com/v1/global"
    paprika_ticker: str = "https://api.coinpaprika.com/v1/tickers/{ticker_id}"
```

**Interval mapping**:
- `okx_period: dict = {"15m":"15m", "1h":"1H", "4h":"4H"}` (compartido)
- Eliminar `bybit_oi_interval`, `binance_ls_period`

**Bucket config**: Eliminar binance/bybit. `www.okx.com` → `capacity=20, refill_rate=10.0`.

#### [MODIFY] [symbols.py](file:///f:/TradingBotML/piperline/config/symbols.py)
- Eliminar `bybit_symbol`
- Actualizar `DEFAULT_SYMBOL_SPECS`

---

### Enricher

#### [MODIFY] [enricher.py](file:///f:/TradingBotML/piperline/collectors/enricher.py)
- Imports de `.okx`
- Constructor: añadir `taker_volume: OKXTakerVolumeCollector`
- `enrich_range()`:
  - Fetch taker volume data → ASOF join → `taker_buy_vol = buyVol` en cada candle
  - Calcular `volume_anomaly = current_vol / avg(vol últimas 20 velas)`
  - Calcular `news_specificity` (0.0 global, 1.0 específico, 0.5 mixto)
- `_get_default_enricher()`: actualizar

---

### News Bug Fixes

#### [MODIFY] [news.py](file:///f:/TradingBotML/piperline/collectors/news.py)
- **Bug 1** (L177): `published is None or` → `published is not None and`
- **Bug 2**: `published_ts` real en vez de fetch time
- **Bug 3**: Tracking especificidad

---

### Schema

#### [MODIFY] [migrations.py](file:///f:/TradingBotML/piperline/storage/migrations.py)
- `CANDLES_COLUMNS` ← `("news_specificity", "DOUBLE")`, `("volume_anomaly", "DOUBLE")`
- `NEWS_CACHE_COLUMNS` ← `("published_ts", "BIGINT")`

---

### Collectors \_\_init\_\_

#### [MODIFY] [\_\_init\_\_.py](file:///f:/TradingBotML/piperline/collectors/__init__.py)
Imports desde `.okx`.

---

### Orchestrator

#### [MODIFY] [pipeline.py](file:///f:/TradingBotML/piperline/orchestrator/pipeline.py)
Imports OKX, type hints actualizados, instanciar `OKXTakerVolumeCollector`.

#### [MODIFY] [gap_filler.py](file:///f:/TradingBotML/piperline/orchestrator/gap_filler.py)
Imports OKX, type hints actualizados.

---

### Entry Points

#### [MODIFY] [main.py](file:///f:/TradingBotML/piperline/main.py)
Imports actualizados, instanciar todos los collectors OKX incluyendo taker volume.

#### [MODIFY] [diagnostico.py](file:///f:/TradingBotML/piperline/diagnostico.py)
Imports actualizados.

---

### Tests

#### [NEW] tests/collectors/\_\_init\_\_.py
#### [NEW] tests/collectors/okx/\_\_init\_\_.py
#### [NEW] tests/collectors/okx/test_klines.py
#### [NEW] tests/collectors/okx/test_funding.py
#### [NEW] tests/collectors/okx/test_ls_ratio.py
#### [NEW] tests/collectors/okx/test_open_interest.py
#### [NEW] tests/collectors/okx/test_taker_volume.py 🆕

Cada file con 4 tests: `empty_on_unknown_symbol`, `parses_response_correctly`, `handles_http_error`, `pagination_advances_cursor`.

---

## Verification Plan

### Automated Tests
```bash
python -m pytest piperline/tests/ -v
python -m pytest piperline/tests/collectors/okx/ -v
```

### Static Verification
```bash
# Verificar cero imports de binance/bybit
grep -rn "binance\|bybit" piperline/ --include="*.py" | grep -v __pycache__
```

### Diagnostics
```bash
python -m piperline.diagnostico
```
