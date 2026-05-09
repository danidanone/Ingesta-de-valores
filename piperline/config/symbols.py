"""Symbol metadata definitions."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SymbolSpec:
    symbol: str
    okx_symbol: str
    okx_ct_val: float
    bybit_symbol: str | None = None


DEFAULT_SYMBOL_SPECS: list[SymbolSpec] = [
    SymbolSpec("BTCUSDT", "BTC-USDT-SWAP", 0.01, "BTCUSDT"),
    SymbolSpec("ETHUSDT", "ETH-USDT-SWAP", 0.1, "ETHUSDT"),
    SymbolSpec("SOLUSDT", "SOL-USDT-SWAP", 1.0, "SOLUSDT"),
    SymbolSpec("BNBUSDT", "BNB-USDT-SWAP", 0.1, "BNBUSDT"),
    SymbolSpec("XRPUSDT", "XRP-USDT-SWAP", 100.0, "XRPUSDT"),
    SymbolSpec("ADAUSDT", "ADA-USDT-SWAP", 100.0, "ADAUSDT"),
    SymbolSpec("AVAXUSDT", "AVAX-USDT-SWAP", 1.0, "AVAXUSDT"),
    SymbolSpec("DOGEUSDT", "DOGE-USDT-SWAP", 1000.0, "DOGEUSDT"),
    SymbolSpec("DOTUSDT", "DOT-USDT-SWAP", 10.0, "DOTUSDT"),
    SymbolSpec("LINKUSDT", "LINK-USDT-SWAP", 10.0, "LINKUSDT"),
]


def symbol_specs_by_name() -> dict[str, SymbolSpec]:
    return {spec.symbol: spec for spec in DEFAULT_SYMBOL_SPECS}
