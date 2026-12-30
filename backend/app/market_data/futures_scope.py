"""Active derivatives universe shared by ChartAnalyzer futures routes."""
from __future__ import annotations

import re

ALLOWED_FUTURES_SYMBOLS = frozenset({"BTCUSDT", "ETHUSDT", "ZECUSDT", "SOLUSDT", "XRPUSDT", "NEARUSDT"})
def normalize_futures_symbol(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("futures symbol must be a string")
    normalized = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{2,24}USDT", normalized):
        raise ValueError("futures symbol must be a USDT perpetual symbol")
    if normalized not in ALLOWED_FUTURES_SYMBOLS:
        allowed = ", ".join(sorted(ALLOWED_FUTURES_SYMBOLS))
        raise ValueError(f"futures symbol is outside the active Atlas universe; allowed: {allowed}")
    return normalized
