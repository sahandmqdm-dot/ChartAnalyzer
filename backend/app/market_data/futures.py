from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.market_data.symbol import Symbol


class FuturesMarketDataError(RuntimeError):
    """Raised when a derivatives market-data provider fails or returns invalid data."""


class FuturesOverview(BaseModel):
    model_config = ConfigDict(frozen=True)

    provider: str
    market_type: str
    symbol: str
    mark_price: Decimal = Field(gt=0)
    index_price: Decimal = Field(gt=0)
    funding_rate: Decimal
    open_interest: Decimal = Field(ge=0)
    open_interest_value: Decimal = Field(ge=0)
    next_funding_time: datetime | None = None
    observed_at: datetime

    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime must be timezone-aware")
        return value.astimezone(UTC)


class FuturesMarketDataProvider(Protocol):
    name: str

    async def fetch_overview(self, symbol: str) -> FuturesOverview:
        """Fetch a normalized linear perpetual-futures market snapshot."""


class _HttpFuturesAdapter:
    name = "futures"
    timeout = 10.0

    def __init__(self, client: httpx.AsyncClient | None = None):
        self._client = client

    async def _get_json(self, url: str, params: dict[str, str]) -> dict | list:
        client = self._client
        own_client = client is None
        if own_client:
            client = httpx.AsyncClient(timeout=self.timeout)
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise FuturesMarketDataError("Futures market-data request failed") from exc
        finally:
            if own_client and client is not None:
                await client.aclose()
        if not isinstance(payload, (dict, list)):
            raise FuturesMarketDataError("Futures provider returned an unexpected payload")
        return payload


class BinanceUsdmFuturesAdapter(_HttpFuturesAdapter):
    """Public Binance USDⓈ-M linear perpetual market-data adapter."""

    name = "binance_usdm_futures"

    async def fetch_overview(self, symbol: str) -> FuturesOverview:
        normalized = str(Symbol(symbol))
        premium = await self._get_json(
            "https://fapi.binance.com/fapi/v1/premiumIndex",
            {"symbol": normalized},
        )
        interest = await self._get_json(
            "https://fapi.binance.com/fapi/v1/openInterest",
            {"symbol": normalized},
        )
        if not isinstance(premium, dict) or not isinstance(interest, dict):
            raise FuturesMarketDataError("Binance returned an unexpected futures payload")
        try:
            mark = Decimal(str(premium["markPrice"]))
            index = Decimal(str(premium["indexPrice"]))
            open_interest = Decimal(str(interest["openInterest"]))
            next_time = datetime.fromtimestamp(
                int(premium["nextFundingTime"]) / 1000, tz=UTC
            )
            return FuturesOverview(
                provider=self.name,
                market_type="linear_perpetual",
                symbol=normalized,
                mark_price=mark,
                index_price=index,
                funding_rate=Decimal(str(premium["lastFundingRate"])),
                open_interest=open_interest,
                open_interest_value=open_interest * mark,
                next_funding_time=next_time,
                observed_at=datetime.now(UTC),
            )
        except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
            raise FuturesMarketDataError("Binance returned invalid futures market data") from exc


class BybitLinearFuturesAdapter(_HttpFuturesAdapter):
    """Public Bybit V5 linear perpetual market-data adapter."""

    name = "bybit_linear_futures"

    async def fetch_overview(self, symbol: str) -> FuturesOverview:
        normalized = str(Symbol(symbol))
        payload = await self._get_json(
            "https://api.bybit.com/v5/market/tickers",
            {"category": "linear", "symbol": normalized},
        )
        if not isinstance(payload, dict) or payload.get("retCode") != 0:
            raise FuturesMarketDataError("Bybit returned an unsuccessful futures response")
        result = payload.get("result")
        rows = result.get("list") if isinstance(result, dict) else None
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise FuturesMarketDataError("Bybit returned an unexpected futures ticker payload")
        ticker = rows[0]
        try:
            next_time_raw = ticker.get("nextFundingTime")
            next_time = (
                datetime.fromtimestamp(int(next_time_raw) / 1000, tz=UTC)
                if next_time_raw
                else None
            )
            return FuturesOverview(
                provider=self.name,
                market_type="linear_perpetual",
                symbol=normalized,
                mark_price=Decimal(str(ticker["markPrice"])),
                index_price=Decimal(str(ticker["indexPrice"])),
                funding_rate=Decimal(str(ticker["fundingRate"])),
                open_interest=Decimal(str(ticker["openInterest"])),
                open_interest_value=Decimal(str(ticker.get("openInterestValue", "0"))),
                next_funding_time=next_time,
                observed_at=datetime.now(UTC),
            )
        except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
            raise FuturesMarketDataError("Bybit returned invalid futures market data") from exc


def _okx_rows(payload: dict | list, endpoint: str) -> list[dict]:
    if not isinstance(payload, dict) or payload.get("code") != "0":
        raise FuturesMarketDataError(f"OKX returned an unsuccessful {endpoint} response")
    rows = payload.get("data")
    if not isinstance(rows, list) or not rows or any(not isinstance(row, dict) for row in rows):
        raise FuturesMarketDataError(f"OKX returned an unexpected {endpoint} payload")
    return rows


class OKXLinearFuturesAdapter(_HttpFuturesAdapter):
    """Public OKX V5 linear USDT-swap market-data adapter."""

    name = "okx_linear_futures"
    base_url = "https://www.okx.com"

    async def fetch_overview(self, symbol: str) -> FuturesOverview:
        if self._client is None:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                return await OKXLinearFuturesAdapter(client).fetch_overview(symbol)
        normalized = str(Symbol(symbol))
        if not normalized.endswith("USDT") or len(normalized) <= 4:
            raise ValueError("OKX linear adapter currently supports USDT-settled symbols only")
        base = normalized[:-4]
        inst_id = f"{base}-USDT-SWAP"
        index_id = f"{base}-USDT"
        mark, funding, interest, index = await asyncio.gather(
            self._get_json(f"{self.base_url}/api/v5/public/mark-price",
                           {"instType": "SWAP", "instId": inst_id}),
            self._get_json(f"{self.base_url}/api/v5/public/funding-rate",
                           {"instId": inst_id}),
            self._get_json(f"{self.base_url}/api/v5/public/open-interest",
                           {"instType": "SWAP", "instId": inst_id}),
            self._get_json(f"{self.base_url}/api/v5/market/index-tickers",
                           {"instId": index_id}),
        )
        try:
            mark_row = _okx_rows(mark, "mark price")[0]
            funding_row = _okx_rows(funding, "funding rate")[0]
            interest_row = _okx_rows(interest, "open interest")[0]
            index_row = _okx_rows(index, "index ticker")[0]
            for row in (mark_row, funding_row, interest_row):
                if row.get("instId") != inst_id:
                    raise ValueError("instrument provenance mismatch")
            if index_row.get("instId") != index_id:
                raise ValueError("index provenance mismatch")
            now = datetime.now(UTC)
            now_ms = int(now.timestamp() * 1000)
            for row in (mark_row, funding_row, interest_row, index_row):
                source_ts = int(row.get("ts", "0"))
                if source_ts <= 0 or source_ts > now_ms + 5_000 or now_ms - source_ts > 120_000:
                    raise ValueError("OKX source timestamp is stale or invalid")
            mark_price = Decimal(str(mark_row["markPx"]))
            index_price = Decimal(str(index_row["idxPx"]))
            funding_rate = Decimal(str(funding_row["fundingRate"]))
            open_interest = Decimal(str(interest_row["oi"]))
            open_interest_value = Decimal(str(interest_row.get("oiUsd", "0")))
            if open_interest_value == 0 and interest_row.get("oiCcy"):
                open_interest_value = Decimal(str(interest_row["oiCcy"])) * mark_price
            values = (mark_price, index_price, funding_rate, open_interest, open_interest_value)
            if any(not value.is_finite() for value in values):
                raise ValueError("non-finite OKX market data")
            next_time_raw = funding_row.get("nextFundingTime")
            next_time = (datetime.fromtimestamp(int(next_time_raw) / 1000, tz=UTC)
                         if next_time_raw else None)
            return FuturesOverview(
                provider=self.name, market_type="linear_perpetual", symbol=normalized,
                mark_price=mark_price, index_price=index_price, funding_rate=funding_rate,
                open_interest=open_interest, open_interest_value=open_interest_value,
                next_funding_time=next_time, observed_at=now,
            )
        except (KeyError, ValueError, TypeError, ArithmeticError, OverflowError) as exc:
            if isinstance(exc, FuturesMarketDataError):
                raise
            raise FuturesMarketDataError("OKX returned invalid linear futures market data") from exc
