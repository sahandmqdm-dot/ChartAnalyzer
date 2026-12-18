from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from app.market_data.futures import (
    BinanceUsdmFuturesAdapter,
    BybitLinearFuturesAdapter,
    FuturesMarketDataError,
    OKXLinearFuturesAdapter,
)


@pytest.mark.asyncio
async def test_binance_futures_adapter_normalizes_mark_funding_and_open_interest():
    def handler(request):
        if request.url.path.endswith("/premiumIndex"):
            return httpx.Response(200, json={
                "symbol": "BTCUSDT",
                "markPrice": "101.5",
                "indexPrice": "101.0",
                "lastFundingRate": "0.0001",
                "nextFundingTime": 1_800_000_000_000,
            })
        return httpx.Response(200, json={"symbol": "BTCUSDT", "openInterest": "12.5"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await BinanceUsdmFuturesAdapter(client).fetch_overview("btcusdt")

    assert result.provider == "binance_usdm_futures"
    assert result.market_type == "linear_perpetual"
    assert result.symbol == "BTCUSDT"
    assert result.mark_price == Decimal("101.5")
    assert result.index_price == Decimal("101.0")
    assert result.funding_rate == Decimal("0.0001")
    assert result.open_interest == Decimal("12.5")
    assert result.open_interest_value == Decimal("1268.75")
    assert result.next_funding_time == datetime.fromtimestamp(
        1_800_000_000, tz=UTC
    )


@pytest.mark.asyncio
async def test_bybit_futures_adapter_normalizes_linear_ticker():
    def handler(request):
        assert request.url.params["category"] == "linear"
        assert request.url.params["symbol"] == "ETHUSDT"
        return httpx.Response(200, json={
            "retCode": 0,
            "result": {"list": [{
                "symbol": "ETHUSDT",
                "markPrice": "3000",
                "indexPrice": "2998",
                "fundingRate": "-0.0002",
                "openInterest": "1500",
                "openInterestValue": "4500000",
                "nextFundingTime": "1800000000000",
            }]},
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await BybitLinearFuturesAdapter(client).fetch_overview("ethusdt")

    assert result.provider == "bybit_linear_futures"
    assert result.mark_price == Decimal(3000)
    assert result.index_price == Decimal(2998)
    assert result.funding_rate == Decimal("-0.0002")
    assert result.open_interest == Decimal(1500)
    assert result.open_interest_value == Decimal(4500000)


@pytest.mark.asyncio
async def test_futures_adapter_rejects_invalid_symbol():
    with pytest.raises(ValueError, match="symbol"):
        await BinanceUsdmFuturesAdapter().fetch_overview("BTC/USDT")


@pytest.mark.asyncio
async def test_bybit_futures_adapter_rejects_exchange_error():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"retCode": 10001, "retMsg": "invalid symbol"}
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(FuturesMarketDataError, match="unsuccessful"):
            await BybitLinearFuturesAdapter(client).fetch_overview("BTCUSDT")


@pytest.mark.asyncio
async def test_futures_adapter_normalizes_http_errors():
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(FuturesMarketDataError, match="request failed"):
            await BinanceUsdmFuturesAdapter(client).fetch_overview("BTCUSDT")


@pytest.mark.asyncio
async def test_okx_futures_adapter_normalizes_public_linear_market_data():
    now_ms = int(datetime.now(UTC).timestamp() * 1000)

    def handler(request):
        assert request.url.params.get("instId") in {"BTC-USDT-SWAP", "BTC-USDT"}
        if request.url.path.endswith("/mark-price"):
            row = {"instId": "BTC-USDT-SWAP", "markPx": "46718.7", "ts": str(now_ms)}
        elif request.url.path.endswith("/funding-rate"):
            row = {"instId": "BTC-USDT-SWAP", "fundingRate": "-0.0001",
                   "nextFundingTime": str(now_ms + 3_600_000), "ts": str(now_ms)}
        elif request.url.path.endswith("/open-interest"):
            row = {"instId": "BTC-USDT-SWAP", "oi": "3156", "oiCcy": "31.56",
                   "oiUsd": "1471795", "ts": str(now_ms)}
        else:
            row = {"instId": "BTC-USDT", "idxPx": "46733.2", "ts": str(now_ms)}
        return httpx.Response(200, json={"code": "0", "data": [row], "msg": ""})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await OKXLinearFuturesAdapter(client).fetch_overview("btcusdt")

    assert result.provider == "okx_linear_futures"
    assert result.market_type == "linear_perpetual"
    assert result.symbol == "BTCUSDT"
    assert result.mark_price == Decimal("46718.7")
    assert result.index_price == Decimal("46733.2")
    assert result.funding_rate == Decimal("-0.0001")
    assert result.open_interest == Decimal(3156)
    assert result.open_interest_value == Decimal(1471795)
    assert result.next_funding_time is not None


@pytest.mark.asyncio
async def test_okx_futures_adapter_rejects_stale_source_timestamps():
    stale = str(int(datetime.now(UTC).timestamp() * 1000) - 180_000)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={
        "code": "0", "data": [{"instId": "BTC-USDT-SWAP", "markPx": "100", "ts": stale}],
    }))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(FuturesMarketDataError, match="invalid linear futures"):
            await OKXLinearFuturesAdapter(client).fetch_overview("BTCUSDT")
