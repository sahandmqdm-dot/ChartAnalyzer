import hashlib
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.market_data.atlas_gateway import AtlasGatewaySpotAdapter
from app.market_data.provider import MarketDataProvider, MarketDataProviderError

TOKEN = "atlas-read-only-test-token-0000000000000000"
NOW = datetime.now(UTC)


def make_row(timestamp: datetime, symbol: str = "BTCIRT") -> dict:
    timestamp_ms = int(timestamp.timestamp() * 1000)
    available_at = NOW - timedelta(seconds=30)
    available_at_ms = int(available_at.timestamp() * 1000)
    source_row_key = hashlib.sha256(
        f"nobitex|{symbol}|1|{timestamp_ms // 1000}".encode()
    ).hexdigest()
    return {
        "timestamp_ms": timestamp_ms,
        "open": "100.10",
        "high": "110.20",
        "low": "90.05",
        "close": "105.50",
        "volume": "12.345",
        "price_unit": "IRT_TOMAN" if symbol.endswith("IRT") else "USDT",
        "quote_unit": "IRR" if symbol.endswith("IRT") else "USDT",
        "normalization": "TOMAN_TO_IRR_X10" if symbol.endswith("IRT") else "IDENTITY",
        "price_unit_contract": ({
            "schema_version": "atlas.price-units.v1",
            "price_unit": "IRT_TOMAN",
            "quote_unit": "IRR",
            "source_price_unit": "TOMAN",
            "normalization": "TOMAN_TO_IRR_X10",
            "multiplier": "10",
        } if symbol.endswith("IRT") else {
            "schema_version": "atlas.price-units.v1",
            "price_unit": "USDT",
            "quote_unit": "USDT",
            "source_price_unit": "USDT",
            "normalization": "IDENTITY",
            "multiplier": "1",
        }),
        "canonical_prices": ({
            "open": "1001.00", "high": "1102.00",
            "low": "900.50", "close": "1055.00",
        } if symbol.endswith("IRT") else {
            "open": "100.10", "high": "110.20",
            "low": "90.05", "close": "105.50",
        }),
        "received_at_ms": int(NOW.timestamp() * 1000),
        "processed_at_ms": int(NOW.timestamp() * 1000) + 10,
        "provider": "nobitex.public.api",
        "source_row_key": source_row_key,
        "origin": "LIVE_RESPONSE",
        "observed_at": datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC).isoformat(),
        "available_at": available_at.isoformat(),
        "observed_at_ms": timestamp_ms,
        "available_at_ms": available_at_ms,
        "first_observed_at_ms": available_at_ms,
        "lineage_verified": True,
        "provenance_verified": True,
        "clock_authority_lineage_verified": True,
        "clock_authority_cycle_id": "clock-cycle-1",
        "clock_authority_cycle_recorded_at": "2026-12-17T18:00:00+00:00",
        "clock_authority_cycle_age_seconds": 5.0,
        "clock_authority_offset_ms": 42.0,
        "clock_authority_uncertainty_ms": 64.0,
        "clock_authority_independent_groups": 2,
        "clock_authority_journal_records_verified": 42,
        "clock_authority_gate_sha256": "a" * 64,
    }


def make_payload(rows, *, quality="HEALTHY", freshness="FRESH",
                 provenance="PIT_ELIGIBLE", has_more=False):
    return {
        "schema_version": "atlas.market-data.v1",
        "price_unit_schema_version": "atlas.price-units.v1",
        "venue_id": "nobitex",
        "product_type": "SPOT",
        "symbol": "BTCIRT",
        "resolution": "1",
        "as_of_ms": int(NOW.timestamp() * 1000),
        "count": len(rows),
        "candles": rows,
        "evidence": {
            "evidence_id": "ev-1",
            "snapshot_id": "snap-1",
            "feed_kind": "OHLCV",
            "source": "nobitex.public.api",
            "independence_group": "nobitex:spot:BTCIRT:candles",
            "status": "ACCEPTED",
            "payload_sha256": hashlib.sha256(json.dumps(
                rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
            ).encode("utf-8")).hexdigest(),
            "source_timestamp_ms": rows[-1]["timestamp_ms"],
            "received_at_ms": max(row["first_observed_at_ms"] for row in rows),
            "processed_at_ms": max(row["processed_at_ms"] for row in rows),
            "source_row_keys": [row["source_row_key"] for row in rows],
            "timestamp_basis": "EXCHANGE_EVENT",
            "clock_authority_lineage": [{
                "cycle_id": "clock-cycle-1",
                "cycle_recorded_at": "2026-12-17T18:00:00+00:00",
                "uncertainty_ms": 64.0,
                "independent_groups": 2,
                "journal_records_verified": 42,
                "gate_payload_sha256": "a" * 64,
            }],
            "point_in_time_eligible": True,
        } if rows and provenance == "PIT_ELIGIBLE" else None,
        "provenance_status": provenance if rows else "MISSING",
        "clock_authority_lineage_verified": bool(rows),
        "clock_authority_lineage_cycles": 1 if rows else 0,
        "point_in_time_eligible": bool(rows) and provenance == "PIT_ELIGIBLE",
        "freshness_status": freshness,
        "latest_age_ms": 1000,
        "has_more": has_more,
        "next_before_ms": rows[0]["timestamp_ms"] if rows else None,
        "quality": quality,
        "read_only": True,
        "live_trading_enabled": False,
        "risk_authorized": False,
        "order_submission_enabled": False,
    }


def ready_clock_authority():
    return {
        "schema": "atlas.clock-authority.status.v1",
        "status": "AVAILABLE",
        "journal_integrity": "VALID",
        "authority_policy_status": "PASS_FOR_LOCAL_TIMESTAMPING",
        "timestamp_ingestion_allowed": True,
        "consensus": {"status": "CONSENSUS", "independent_groups": 2},
        "pit_certified": False,
        "execution_authorized": False,
        "live_trading_enabled": False,
    }


def ready_clock_ingestion_gate():
    return {
        "schema": "atlas.clock-authority.ingestion-gate.v1",
        "status": "PASS_FOR_LOCAL_TIMESTAMPING",
        "timestamp_ingestion_allowed": True,
        "journal_integrity": "VALID",
        "journal_records_verified": 42,
        "broken_sequence": None,
        "authority_policy_status": "PASS_FOR_LOCAL_TIMESTAMPING",
        "reasons": [],
        "cycle_age_seconds": 25.0,
        "max_cycle_age_seconds": 180.0,
        "consensus": {
            "status": "CONSENSUS",
            "accepted_sources": ["ntp-a", "ntp-b"],
            "independent_groups": 2,
            "verified_independent_groups": 2,
            "uncertainty_ms": 50.0,
        },
        "pit_certified": False,
        "execution_authorized": False,
        "live_trading_enabled": False,
    }


def make_adapter(handler, *, clock_status=None, clock_gate_status=None, **kwargs):
    def dispatch(request):
        if request.url.path == "/api/v1/market-data/clock-authority":
            assert request.headers["Authorization"] == f"Bearer {TOKEN}"
            return httpx.Response(200, json=clock_status or ready_clock_authority())
        if request.url.path == "/api/v1/market-data/clock-authority/ingestion-gate":
            assert request.headers["Authorization"] == f"Bearer {TOKEN}"
            return httpx.Response(200, json=clock_gate_status or ready_clock_ingestion_gate())
        return handler(request)

    transport = httpx.MockTransport(dispatch)
    client = httpx.AsyncClient(transport=transport)
    adapter = AtlasGatewaySpotAdapter(
        client=client,
        base_url="http://127.0.0.1:8770",
        token=TOKEN,
        clock=lambda: NOW,
        clock_authority_url="http://127.0.0.1:8766/api/v1/market-data/clock-authority",
        clock_authority_token=TOKEN,
        **kwargs,
    )
    return adapter, client


@pytest.mark.asyncio
async def test_adapter_matches_market_data_provider_contract():
    adapter = AtlasGatewaySpotAdapter(
        base_url="http://127.0.0.1:8770", token=TOKEN, clock=lambda: NOW
    )
    provider: MarketDataProvider = adapter
    assert provider.name == "atlas_gateway_spot"
    assert callable(provider.fetch_ohlcv)
    assert callable(provider.fetch_historical_ohlcv)


@pytest.mark.asyncio
async def test_fetch_ohlcv_blocks_when_central_clock_authority_has_no_quorum():
    blocked = ready_clock_authority()
    blocked.update({
        "status": "NO_CYCLE",
        "journal_integrity": "VALID",
        "authority_policy_status": "BLOCKED",
        "timestamp_ingestion_allowed": False,
        "consensus": {"status": "NO_QUORUM", "independent_groups": 0},
    })

    def candle_handler(_request):
        pytest.fail("candle gateway must not be called when clock authority is blocked")

    adapter, client = make_adapter(candle_handler, clock_status=blocked)
    try:
        with pytest.raises(MarketDataProviderError, match="Clock Authority blocked"):
            await adapter.fetch_ohlcv("BTCIRT", "1m", limit=10)
    finally:
        await client.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutate",
    [
        lambda gate: gate.update({"cycle_age_seconds": 181.0}),
        lambda gate: gate["consensus"].update({"verified_independent_groups": 1}),
        lambda gate: gate["consensus"].update({"uncertainty_ms": 100.01}),
        lambda gate: gate.update({"journal_integrity": "BROKEN"}),
    ],
)
async def test_fetch_ohlcv_blocks_when_central_ingestion_gate_is_not_ready(mutate):
    gate = ready_clock_ingestion_gate()
    mutate(gate)

    def candle_handler(_request):
        pytest.fail("candle gateway must not be called when central ingestion gate is blocked")

    adapter, client = make_adapter(candle_handler, clock_gate_status=gate)
    try:
        with pytest.raises(MarketDataProviderError, match="ingestion gate blocked"):
            await adapter.fetch_ohlcv("BTCIRT", "1m", limit=10)
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_uses_authenticated_central_gateway():
    opened = (NOW - timedelta(minutes=2)).replace(microsecond=0)
    row = make_row(opened)

    def handler(request):
        assert request.url.host == "127.0.0.1"
        assert request.url.path == "/v1/candles"
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert request.url.params["symbol"] == "BTCIRT"
        assert request.url.params["resolution"] == "1"
        assert request.url.params["require_clock_authority"] == "true"
        return httpx.Response(200, json=make_payload([row]))

    adapter, client = make_adapter(handler)
    try:
        candles = await adapter.fetch_ohlcv("bt cirt".replace(" ", ""), "1m", limit=10)
    finally:
        await client.aclose()

    assert len(candles) == 1
    assert candles[0].timestamp == datetime.fromtimestamp(row["timestamp_ms"] / 1000, tz=UTC)
    assert str(candles[0].open) == "1001.00"
    assert str(candles[0].close) == "1055.00"
    assert candles[0].is_closed is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload.update({"clock_authority_lineage_verified": False}),
        lambda payload: payload["candles"][0].update({"clock_authority_lineage_verified": False}),
        lambda payload: payload["evidence"]["clock_authority_lineage"][0].update({"uncertainty_ms": 100.1}),
    ],
)
async def test_fetch_ohlcv_rejects_missing_or_invalid_clock_authority_lineage(mutation):
    row = make_row(NOW - timedelta(minutes=2))
    payload = make_payload([row])
    mutation(payload)

    adapter, client = make_adapter(
        lambda _request: httpx.Response(200, json=payload)
    )
    try:
        with pytest.raises(MarketDataProviderError, match="Clock Authority"):
            await adapter.fetch_ohlcv("BTCIRT", "1m", limit=10)
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_fails_closed_on_stale_or_unverified_data():
    row = make_row(NOW - timedelta(minutes=2))

    def stale_handler(_request):
        return httpx.Response(200, json=make_payload([row], freshness="STALE"))

    adapter, client = make_adapter(stale_handler)
    try:
        with pytest.raises(MarketDataProviderError, match="stale"):
            await adapter.fetch_ohlcv("BTCIRT", "1m")
    finally:
        await client.aclose()

    def unverified_handler(_request):
        return httpx.Response(200, json=make_payload(
            [row], quality="DEGRADED", provenance="UNVERIFIED_TIMESTAMP"
        ))

    adapter, client = make_adapter(unverified_handler)
    try:
        with pytest.raises(MarketDataProviderError, match="DEGRADED"):
            await adapter.fetch_ohlcv("BTCIRT", "1m")
    finally:
        await client.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("origin", "BACKFILL"),
        ("lineage_verified", False),
        ("provenance_verified", False),
        ("source_row_key", "synthetic-or-invalid"),
        ("available_at_ms", 1),
    ],
)
async def test_fetch_ohlcv_rejects_unverified_source_row_lineage(field, value):
    row = make_row(NOW - timedelta(minutes=2))
    row[field] = value

    def handler(_request):
        return httpx.Response(200, json=make_payload([row]))

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(MarketDataProviderError, match="payload is invalid"):
            await adapter.fetch_ohlcv("BTCIRT", "1m")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_wrong_event_time_basis():
    row = make_row(NOW - timedelta(minutes=2))

    def handler(_request):
        payload = make_payload([row])
        payload["evidence"]["timestamp_basis"] = "EXCHANGE_RESPONSE"
        return httpx.Response(200, json=payload)

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(MarketDataProviderError, match="evidence identity"):
            await adapter.fetch_ohlcv("BTCIRT", "1m")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_wrong_market_identity():
    row = make_row(NOW - timedelta(minutes=2))

    def handler(_request):
        payload = make_payload([row])
        payload["product_type"] = "LINEAR_PERPETUAL"
        return httpx.Response(200, json=payload)

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(MarketDataProviderError, match="identity"):
            await adapter.fetch_ohlcv("BTCIRT", "1m")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_historical_ohlcv_pages_backwards_and_sorts():
    base = NOW.replace(second=0, microsecond=0)
    t1 = base - timedelta(minutes=10)
    t2 = base - timedelta(minutes=9)
    t3 = base - timedelta(minutes=8)
    t4 = base - timedelta(minutes=7)
    t5 = base - timedelta(minutes=6)
    requests = []

    def handler(request):
        requests.append(dict(request.url.params))
        if "before_ms" not in request.url.params:
            return httpx.Response(200, json=make_payload(
                [make_row(t3), make_row(t4), make_row(t5)], has_more=True
            ))
        return httpx.Response(200, json=make_payload(
            [make_row(t1), make_row(t2)], freshness="NOT_APPLICABLE_HISTORICAL"
        ))

    adapter, client = make_adapter(handler)
    try:
        candles = await adapter.fetch_historical_ohlcv(
            "BTCIRT", "1m", start_time=t1, end_time=t5 + timedelta(minutes=1),
            page_limit=5, max_candles=20,
        )
    finally:
        await client.aclose()

    assert len(candles) == 5
    assert candles == sorted(candles, key=lambda candle: candle.timestamp)
    assert "before_ms" in requests[1]


@pytest.mark.asyncio
async def test_empty_historical_range_returns_empty():
    def handler(_request):
        return httpx.Response(200, json=make_payload([], quality="DEGRADED"))

    adapter, client = make_adapter(handler)
    try:
        candles = await adapter.fetch_historical_ohlcv(
            "BTCIRT", "1m", start_time=NOW-timedelta(days=1),
            end_time=NOW, page_limit=2, max_candles=100,
        )
    finally:
        await client.aclose()
    assert candles == []


def test_adapter_rejects_non_loopback_and_missing_token():
    with pytest.raises(ValueError, match="loopback"):
        AtlasGatewaySpotAdapter(
            base_url="http://0.0.0.0:8770", token=TOKEN, clock=lambda: NOW
        )
    with pytest.raises(ValueError, match="ATLAS_GATEWAY_TOKEN"):
        AtlasGatewaySpotAdapter(
            base_url="http://127.0.0.1:8770", token="", clock=lambda: NOW
        )
    with pytest.raises(ValueError, match="ingestion gate URL"):
        AtlasGatewaySpotAdapter(
            base_url="http://127.0.0.1:8770",
            token=TOKEN,
            clock=lambda: NOW,
            clock_ingestion_gate_url="http://0.0.0.0:8766/api/v1/market-data/clock-authority/ingestion-gate",
        )


@pytest.mark.asyncio
async def test_fetch_ohlcv_rejects_invalid_price_unit_contract():
    row = make_row(NOW - timedelta(minutes=2))
    row["price_unit_contract"]["normalization"] = "IDENTITY"

    def handler(_request):
        return httpx.Response(200, json=make_payload([row]))

    adapter, client = make_adapter(handler)
    try:
        with pytest.raises(MarketDataProviderError, match="payload is invalid"):
            await adapter.fetch_ohlcv("BTCIRT", "1m")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_fetch_ohlcv_uses_identity_for_usdt_quote():
    timestamp = NOW - timedelta(minutes=2)
    row = make_row(timestamp, symbol="BTCUSDT")
    payload = make_payload([row])
    payload["symbol"] = "BTCUSDT"
    payload["evidence"]["independence_group"] = "nobitex:spot:BTCUSDT:candles"

    def handler(_request):
        return httpx.Response(200, json=payload)

    adapter, client = make_adapter(handler)
    try:
        candles = await adapter.fetch_ohlcv("BTCUSDT", "1m")
    finally:
        await client.aclose()

    assert len(candles) == 1
    assert str(candles[0].open) == "100.10"
    assert str(candles[0].close) == "105.50"
