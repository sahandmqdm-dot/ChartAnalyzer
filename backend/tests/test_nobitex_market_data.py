from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from app.market_data.nobitex import (
    NobitexSpotAdapter,
)
from app.market_data.provider import MarketDataProvider, MarketDataProviderError

NOW = datetime(2026, 11, 24, 20, 0, tzinfo=UTC)


def make_payload(
    timestamps: list[int],
    *,
    status: str = "ok",
) -> dict:
    if status != "ok":
        return {"s": status, "errmsg": "test error"}

    count = len(timestamps)
    return {
        "s": "ok",
        "t": timestamps,
        "o": ["100.10"] * count,
        "h": ["110.20"] * count,
        "l": ["90.05"] * count,
        "c": ["105.50"] * count,
        "v": ["12.345"] * count,
    }


def make_adapter(handler, **kwargs):
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)

    adapter = NobitexSpotAdapter(
        client=client,
        clock=lambda: NOW,
        **kwargs,
    )
    return adapter, client


@pytest.mark.asyncio
async def test_nobitex_adapter_matches_provider_contract():
    adapter = NobitexSpotAdapter(clock=lambda: NOW)
    provider: MarketDataProvider = adapter

    assert provider.name == "nobitex_spot"
    assert callable(provider.fetch_ohlcv)
    assert callable(provider.fetch_historical_ohlcv)


@pytest.mark.asyncio
async def test_fetch_ohlcv_converts_udf_payload_to_candles():
    timestamps = [
        int((NOW - timedelta(hours=2)).timestamp()),
        int((NOW - timedelta(hours=1)).timestamp()),
    ]

    def handler(request):
        assert request.url.host == "apiv2.nobitex.ir"
        assert request.url.path == "/market/udf/history"
        assert request.url.params["symbol"] == "BTCIRT"
        assert request.url.params["resolution"] == "60"
        assert request.url.params["page"] == "1"
        return httpx.Response(200, json=make_payload(timestamps))

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_ohlcv("bt cirt".replace(" ", ""), "1h")
    finally:
        await client.aclose()

    assert len(candles) == 2
    assert candles[0].timestamp == datetime.fromtimestamp(
        timestamps[0], tz=UTC
    )
    assert candles[0].open == Decimal("100.10")
    assert candles[0].volume == Decimal("12.345")
    assert candles[0].close_time == candles[0].timestamp + timedelta(
        hours=1, milliseconds=-1
    )
    assert candles[0].is_closed is True


@pytest.mark.asyncio
async def test_fetch_ohlcv_marks_current_candle_as_open():
    timestamp = int((NOW - timedelta(minutes=30)).timestamp())

    def handler(request):
        return httpx.Response(
            200,
            json=make_payload([timestamp]),
        )

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_ohlcv("BTCIRT", "1h")
    finally:
        await client.aclose()

    assert len(candles) == 1
    assert candles[0].is_closed is False


@pytest.mark.asyncio
async def test_fetch_ohlcv_applies_limit_locally():
    timestamps = [
        int((NOW - timedelta(hours=hours)).timestamp())
        for hours in (5, 4, 3, 2, 1)
    ]
    timestamps.sort()

    def handler(request):
        return httpx.Response(200, json=make_payload(timestamps))

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_ohlcv("BTCIRT", "1h", limit=2)
    finally:
        await client.aclose()

    assert len(candles) == 2
    assert candles[0].timestamp == datetime.fromtimestamp(
        timestamps[-2], tz=UTC
    )


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_unsupported_interval():
    adapter = NobitexSpotAdapter(clock=lambda: NOW)

    with pytest.raises(ValueError, match="does not support"):
        await adapter.fetch_ohlcv("BTCIRT", "2h")


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_invalid_limit():
    adapter = NobitexSpotAdapter(clock=lambda: NOW)

    with pytest.raises(ValueError, match="limit"):
        await adapter.fetch_ohlcv("BTCIRT", "1h", limit=501)


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_naive_datetime():
    adapter = NobitexSpotAdapter(clock=lambda: NOW)

    with pytest.raises(ValueError, match="timezone-aware"):
        await adapter.fetch_ohlcv(
            "BTCIRT",
            "1h",
            start_time=datetime(2026, 11, 20),
        )


@pytest.mark.asyncio
async def test_fetch_ohlcv_returns_empty_for_no_data():
    def handler(request):
        return httpx.Response(
            200,
            json={"s": "no_data"},
        )

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_ohlcv("BTCIRT", "1h")
    finally:
        await client.aclose()

    assert candles == []


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_unsuccessful_api_response():
    def handler(request):
        return httpx.Response(
            200,
            json={"s": "error", "errmsg": "Invalid resolution!"},
        )

    adapter, client = make_adapter(handler)

    try:
        with pytest.raises(MarketDataProviderError, match="Invalid resolution"):
            await adapter.fetch_ohlcv("BTCIRT", "1h")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_mismatched_arrays():
    payload = make_payload([int(NOW.timestamp())])
    payload["o"] = []

    def handler(request):
        return httpx.Response(200, json=payload)

    adapter, client = make_adapter(handler)

    try:
        with pytest.raises(
            MarketDataProviderError,
            match="mismatched",
        ):
            await adapter.fetch_ohlcv("BTCIRT", "1h")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_invalid_ohlc():
    payload = make_payload([int((NOW - timedelta(hours=1)).timestamp())])
    payload["h"] = ["50"]

    def handler(request):
        return httpx.Response(200, json=payload)

    adapter, client = make_adapter(handler)

    try:
        with pytest.raises(
            MarketDataProviderError,
            match="invalid candle data",
        ):
            await adapter.fetch_ohlcv("BTCIRT", "1h")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_retries_retryable_status():
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            return httpx.Response(503)

        timestamp = int((NOW - timedelta(hours=1)).timestamp())
        return httpx.Response(
            200,
            json=make_payload([timestamp]),
        )

    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    adapter, client = make_adapter(
        handler,
        max_retries=1,
        retry_base_delay=0.01,
        sleep=fake_sleep,
    )

    try:
        candles = await adapter.fetch_ohlcv("BTCIRT", "1h")
    finally:
        await client.aclose()

    assert len(candles) == 1
    assert attempts == 2
    assert delays == [0.01]


@pytest.mark.asyncio
async def test_historical_fetch_uses_multiple_pages_and_sorts_results():
    base = int((NOW - timedelta(hours=10)).timestamp())
    page_data = {
        1: list(range(base + 5 * 3600, base + 10 * 3600, 3600)),
        2: list(range(base, base + 5 * 3600, 3600)),
    }

    def handler(request):
        page_number = int(request.url.params["page"])
        return httpx.Response(
            200,
            json=make_payload(page_data.get(page_number, [])),
        )

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_historical_ohlcv(
            "BTCIRT",
            "1h",
            start_time=datetime.fromtimestamp(base, tz=UTC),
            end_time=NOW,
            page_limit=5,
            max_candles=20,
        )
    finally:
        await client.aclose()

    assert len(candles) == 10
    assert candles == sorted(candles, key=lambda candle: candle.timestamp)
    assert candles[0].timestamp == datetime.fromtimestamp(base, tz=UTC)


@pytest.mark.asyncio
async def test_historical_fetch_stops_at_max_candles():
    base = int((NOW - timedelta(hours=10)).timestamp())
    timestamps = [
        base + hour * 3600
        for hour in range(5)
    ]

    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json=make_payload(timestamps),
        )

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_historical_ohlcv(
            "BTCIRT",
            "1h",
            start_time=datetime.fromtimestamp(base, tz=UTC),
            end_time=NOW,
            page_limit=5,
            max_candles=3,
        )
    finally:
        await client.aclose()

    assert len(candles) == 3
    assert len(requests) == 1



@pytest.mark.asyncio
async def test_historical_fetch_respects_page_limit():
    base = int((NOW - timedelta(hours=20)).timestamp())
    requests = []

    def handler(request):
        page_number = int(request.url.params["page"])
        requests.append(page_number)

        timestamps = [
            base + (20 - page_number * 5 - offset) * 3600
            for offset in range(5)
        ]

        return httpx.Response(
            200,
            json=make_payload(timestamps),
        )

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_historical_ohlcv(
            "BTCIRT",
            "1h",
            start_time=datetime.fromtimestamp(base, tz=UTC),
            end_time=NOW,
            page_limit=2,
            max_candles=100,
        )
    finally:
        await client.aclose()

    assert requests == [1, 2]
    assert len(candles) == 10
    assert candles == sorted(candles, key=lambda candle: candle.timestamp)
@pytest.mark.asyncio
async def test_historical_fetch_rejects_no_pagination_progress():
    base = int((NOW - timedelta(hours=10)).timestamp())
    timestamps = [
        base + hour * 3600
        for hour in range(5)
    ]

    def handler(request):
        return httpx.Response(
            200,
            json=make_payload(timestamps),
        )

    adapter, client = make_adapter(handler)

    try:
        with pytest.raises(
            MarketDataProviderError,
            match="no backward progress",
        ):
            await adapter.fetch_historical_ohlcv(
                "BTCIRT",
                "1h",
                start_time=datetime.fromtimestamp(
                    base - 86400,
                    tz=UTC,
                ),
                end_time=NOW,
                page_limit=5,
                max_candles=20,
            )
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_historical_fetch_rejects_invalid_page_limit():
    adapter = NobitexSpotAdapter(clock=lambda: NOW)

    with pytest.raises(ValueError, match="page_limit"):
        await adapter.fetch_historical_ohlcv(
            "BTCIRT",
            "1h",
            start_time=NOW - timedelta(days=1),
            end_time=NOW,
            page_limit=0,
        )


@pytest.mark.asyncio
async def test_historical_fetch_rejects_invalid_max_candles():
    adapter = NobitexSpotAdapter(clock=lambda: NOW)

    with pytest.raises(ValueError, match="max_candles"):
        await adapter.fetch_historical_ohlcv(
            "BTCIRT",
            "1h",
            start_time=NOW - timedelta(days=1),
            end_time=NOW,
            max_candles=0,
        )


@pytest.mark.asyncio
async def test_historical_fetch_continues_after_short_page():
    base = int((NOW - timedelta(minutes=600)).timestamp())

    page_one = list(range(base + 60, base + 500 * 60, 60))
    page_two = [base]
    requests = []

    def handler(request):
        page_number = int(request.url.params["page"])
        requests.append(page_number)

        page_data = {
            1: page_one,
            2: page_two,
        }

        return httpx.Response(
            200,
            json=make_payload(page_data.get(page_number, [])),
        )

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_historical_ohlcv(
            "BTCIRT",
            "1m",
            start_time=datetime.fromtimestamp(base, tz=UTC),
            end_time=NOW,
            page_limit=1000,
            max_candles=1000,
        )
    finally:
        await client.aclose()

    assert len(page_one) == 499
    assert len(candles) == 500
    assert requests == [1, 2]
    assert candles[0].timestamp == datetime.fromtimestamp(base, tz=UTC)
    assert candles == sorted(candles, key=lambda candle: candle.timestamp)


@pytest.mark.asyncio
async def test_historical_fetch_keeps_newest_candles_at_limit():
    base = int((NOW - timedelta(hours=10)).timestamp())
    timestamps = [
        base + hour * 3600
        for hour in range(5)
    ]

    def handler(request):
        return httpx.Response(
            200,
            json=make_payload(timestamps),
        )

    adapter, client = make_adapter(handler)

    try:
        candles = await adapter.fetch_historical_ohlcv(
            "BTCIRT",
            "1h",
            start_time=datetime.fromtimestamp(base, tz=UTC),
            end_time=NOW,
            page_limit=5,
            max_candles=3,
        )
    finally:
        await client.aclose()

    assert len(candles) == 3
    assert [candle.timestamp for candle in candles] == [
        datetime.fromtimestamp(timestamp, tz=UTC)
        for timestamp in timestamps[-3:]
    ]
