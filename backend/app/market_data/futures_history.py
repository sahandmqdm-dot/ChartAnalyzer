from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, field_validator

from app.market_data.futures import (
    FuturesMarketDataError,
    _HttpFuturesAdapter,
)
from app.market_data.symbol import Symbol


class FuturesSeriesPoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    value: Decimal
    secondary_value: Decimal | None = None


class FuturesHistory(BaseModel):
    model_config = ConfigDict(frozen=True)

    provider: str
    market_type: str
    symbol: str
    period: str
    funding_rate: list[FuturesSeriesPoint]
    open_interest: list[FuturesSeriesPoint]
    long_short_ratio: list[FuturesSeriesPoint]
    observed_at: datetime

    @field_validator("funding_rate", "open_interest", "long_short_ratio")
    @classmethod
    def chronological(cls, points: list[FuturesSeriesPoint]) -> list[FuturesSeriesPoint]:
        return sorted(points, key=lambda point: point.timestamp)


def _decimal(value: Any) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("non-finite market data")
    return result


def _timestamp(value: Any) -> datetime:
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC)


class _HistoryAdapter(_HttpFuturesAdapter):
    name = "futures_history"

    async def _rows(self, url: str, params: dict[str, str]) -> list[dict[str, Any]]:
        payload = await self._get_json(url, params)
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, dict):
            if payload.get("retCode", 0) != 0:
                raise FuturesMarketDataError("Futures provider returned an unsuccessful response")
            result = payload.get("result")
            rows = result.get("list") if isinstance(result, dict) else None
        else:
            rows = None
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise FuturesMarketDataError("Futures provider returned an unexpected history payload")
        return rows


class BinanceUsdmFuturesHistoryAdapter(_HistoryAdapter):
    name = "binance_usdm_futures"

    async def fetch_history(self, symbol: str, period: str, limit: int) -> FuturesHistory:
        normalized = str(Symbol(symbol))
        base = {"symbol": normalized, "period": period, "limit": str(limit)}
        funding, interest, ratio = await asyncio.gather(
            self._rows(
                "https://fapi.binance.com/fapi/v1/fundingRate",
                {"symbol": normalized, "limit": str(min(limit, 1000))},
            ),
            self._rows("https://fapi.binance.com/futures/data/openInterestHist", base),
            self._rows("https://fapi.binance.com/futures/data/globalLongShortAccountRatio", base),
        )
        try:
            return FuturesHistory(
                provider=self.name,
                market_type="linear_perpetual",
                symbol=normalized,
                period=period,
                funding_rate=[
                    FuturesSeriesPoint(
                        timestamp=_timestamp(row["fundingTime"]),
                        value=_decimal(row["fundingRate"]),
                        secondary_value=_decimal(row["markPrice"]) if row.get("markPrice") else None,
                    )
                    for row in funding
                ],
                open_interest=[
                    FuturesSeriesPoint(
                        timestamp=_timestamp(row["timestamp"]),
                        value=_decimal(row["sumOpenInterest"]),
                        secondary_value=_decimal(row["sumOpenInterestValue"]),
                    )
                    for row in interest
                ],
                long_short_ratio=[
                    FuturesSeriesPoint(
                        timestamp=_timestamp(row["timestamp"]),
                        value=_decimal(row["longShortRatio"]),
                        secondary_value=_decimal(row["longAccount"]),
                    )
                    for row in ratio
                ],
                observed_at=datetime.now(UTC),
            )
        except (KeyError, ValueError, TypeError, ArithmeticError, OverflowError) as exc:
            raise FuturesMarketDataError("Binance returned invalid derivatives history") from exc


class BybitLinearFuturesHistoryAdapter(_HistoryAdapter):
    name = "bybit_linear_futures"

    _period_map: ClassVar[dict[str, str]] = {
        "5m": "5min",
        "15m": "15min",
        "30m": "30min",
        "1h": "1h",
        "4h": "4h",
        "1d": "1d",
    }

    async def fetch_history(self, symbol: str, period: str, limit: int) -> FuturesHistory:
        normalized = str(Symbol(symbol))
        bybit_period = self._period_map[period]
        category_symbol = {"category": "linear", "symbol": normalized}
        funding, interest, ratio = await asyncio.gather(
            self._rows(
                "https://api.bybit.com/v5/market/funding/history",
                {**category_symbol, "limit": str(min(limit, 200))},
            ),
            self._rows(
                "https://api.bybit.com/v5/market/open-interest",
                {**category_symbol, "intervalTime": bybit_period, "limit": str(min(limit, 200))},
            ),
            self._rows(
                "https://api.bybit.com/v5/market/account-ratio",
                {**category_symbol, "period": bybit_period, "limit": str(min(limit, 200))},
            ),
        )
        try:
            return FuturesHistory(
                provider=self.name,
                market_type="linear_perpetual",
                symbol=normalized,
                period=period,
                funding_rate=[
                    FuturesSeriesPoint(
                        timestamp=_timestamp(row["fundingRateTimestamp"]),
                        value=_decimal(row["fundingRate"]),
                    )
                    for row in funding
                ],
                open_interest=[
                    FuturesSeriesPoint(
                        timestamp=_timestamp(row["timestamp"]),
                        value=_decimal(row["openInterest"]),
                    )
                    for row in interest
                ],
                long_short_ratio=[
                    FuturesSeriesPoint(
                        timestamp=_timestamp(row["timestamp"]),
                        value=_decimal(row["buyRatio"]) / _decimal(row["sellRatio"]),
                        secondary_value=_decimal(row["buyRatio"]),
                    )
                    for row in ratio
                ],
                observed_at=datetime.now(UTC),
            )
        except (KeyError, ValueError, TypeError, ArithmeticError, OverflowError, ZeroDivisionError) as exc:
            raise FuturesMarketDataError("Bybit returned invalid derivatives history") from exc


class OKXLinearFuturesHistoryAdapter(_HistoryAdapter):
    """Public OKX V5 history for linear USDT swaps."""

    name = "okx_linear_futures"
    _period_map: ClassVar[dict[str, str]] = {
        "5m": "5m", "15m": "15m", "30m": "30m",
        "1h": "1H", "4h": "4H", "1d": "1D",
    }

    async def _okx_rows(self, url: str, params: dict[str, str]) -> list[Any]:
        payload = await self._get_json(url, params)
        if not isinstance(payload, dict) or payload.get("code") != "0":
            raise FuturesMarketDataError("OKX returned an unsuccessful derivatives history response")
        rows = payload.get("data")
        if not isinstance(rows, list):
            raise FuturesMarketDataError("OKX returned an unexpected derivatives history payload")
        return rows

    async def fetch_history(self, symbol: str, period: str, limit: int) -> FuturesHistory:
        normalized = str(Symbol(symbol))
        if not normalized.endswith("USDT") or len(normalized) <= 4:
            raise ValueError("OKX linear history supports USDT-settled symbols only")
        if period not in self._period_map:
            raise ValueError("unsupported history period")
        base = normalized[:-4]
        inst_id = f"{base}-USDT-SWAP"
        okx_period = self._period_map[period]
        funding, interest, ratio = await asyncio.gather(
            self._okx_rows("https://www.okx.com/api/v5/public/funding-rate-history",
                           {"instId": inst_id, "limit": str(min(limit, 100))}),
            self._okx_rows("https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-history",
                           {"instId": inst_id, "period": okx_period, "limit": str(min(limit, 100))}),
            self._okx_rows("https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio",
                           {"ccy": base, "period": okx_period, "limit": str(min(limit, 100))}),
        )
        try:
            if not funding or not interest or not ratio:
                raise ValueError("OKX returned an empty derivatives history series")
            return FuturesHistory(
                provider=self.name, market_type="linear_perpetual", symbol=normalized,
                period=period,
                funding_rate=[FuturesSeriesPoint(timestamp=_timestamp(row["fundingTime"]),
                    value=_decimal(row.get("realizedRate", row["fundingRate"]))) for row in funding[:limit]],
                open_interest=[FuturesSeriesPoint(timestamp=_timestamp(row[0]),
                    value=_decimal(row[1]), secondary_value=_decimal(row[3]) if len(row) > 3 else None)
                    for row in interest[:limit]],
                long_short_ratio=[FuturesSeriesPoint(timestamp=_timestamp(row[0]),
                    value=_decimal(row[1])) for row in ratio[:limit]],
                observed_at=datetime.now(UTC),
            )
        except (KeyError, IndexError, ValueError, TypeError, ArithmeticError, OverflowError) as exc:
            raise FuturesMarketDataError("OKX returned invalid derivatives history") from exc
