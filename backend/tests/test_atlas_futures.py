from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from app.market_data.atlas_futures import AtlasFuturesEventAdapter
from app.market_data.futures import FuturesMarketDataError


def _event(venue: str = "bitget", *, age_seconds: int = 2, backfill: bool = False) -> dict:
    available = datetime.now(UTC) - timedelta(seconds=age_seconds)
    return {
        "event_id": "evt-1", "venue": venue, "symbol": "BTCUSDT", "market_type": "PERPETUAL",
        "kind": "TICKER", "received_at": available.isoformat(), "available_at": available.isoformat(),
        "observed_at": (available - timedelta(milliseconds=200)).isoformat(), "source": f"{venue}.ticker",
        "is_backfill": backfill, "pit_candidate": not backfill,
        "payload": {"symbol": "BTCUSDT", "mark_price": "100", "index_price": "99.9",
                    "funding_rate": "0.0001", "open_interest": "25", "open_interest_unit": "BASE_ASSET", "next_funding_time_ms": None},
    }


def _clock_gate() -> dict:
    return {"schema": "atlas.clock-authority.ingestion-gate.v1", "status": "PASS_FOR_LOCAL_TIMESTAMPING",
            "timestamp_ingestion_allowed": True, "journal_integrity": "VALID", "broken_sequence": None,
            "authority_policy_status": "PASS_FOR_LOCAL_TIMESTAMPING", "reasons": [],
            "cycle_age_seconds": 1, "max_cycle_age_seconds": 60, "journal_records_verified": 5,
            "consensus": {"uncertainty_ms": 10, "independent_groups": 2,
                          "verified_independent_groups": 2, "accepted_sources": ["ntp-a", "ntp-b"]},
            "pit_certified": False, "execution_authorized": False, "live_trading_enabled": False}


def _adapter(payload: dict, *, clock_blocked: bool = False) -> AtlasFuturesEventAdapter:
    payload["clock_gate"] = _clock_gate()
    if clock_blocked:
        payload["clock_gate"]["status"] = "BLOCKED"
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["symbol"] == "BTCUSDT"
        assert request.url.params["kind"] == "TICKER"
        assert request.headers["Authorization"] == "Bearer " + "t" * 40
        return httpx.Response(200, json=payload)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AtlasFuturesEventAdapter(client, token="t" * 40)


@pytest.mark.anyio
async def test_atlas_futures_overview_uses_fresh_canonical_ticker() -> None:
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [_event("bitget"), _event("gate", age_seconds=3)],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        result = await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()
    assert result.provider == "atlas_market_data:bitget"
    assert result.mark_price == Decimal(100)
    assert result.open_interest_value == Decimal(2500)
    assert result.observed_at.tzinfo == UTC


@pytest.mark.anyio
async def test_atlas_futures_overview_rejects_stale_or_backfill_only() -> None:
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [_event(age_seconds=180), _event(backfill=True)],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        with pytest.raises(FuturesMarketDataError):
            await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()


def test_atlas_market_data_url_must_be_loopback() -> None:
    from app.settings import Settings

    with pytest.raises(ValueError, match="loopback"):
        Settings(_env_file=None, APP_SECRET="s" * 32,
                 ATLAS_MARKET_DATA_URL="https://example.com/api/v1/market-data/events")


@pytest.mark.anyio
async def test_atlas_futures_overview_fails_closed_when_clock_gate_blocks() -> None:
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [_event()],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload, clock_blocked=True)
    try:
        with pytest.raises(FuturesMarketDataError, match="Clock Authority"):
            await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("venue", ["bitget", "gate", "kucoin", "mexc", "okx"])
async def test_atlas_futures_overview_accepts_only_approved_venues_with_explicit_base_unit(venue):
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [_event(venue)],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        result = await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()
    assert result.provider == f"atlas_market_data:{venue}"
    assert result.open_interest == Decimal(25)
    assert result.open_interest_value == Decimal(2500)


@pytest.mark.anyio
async def test_open_interest_contracts_require_and_apply_contract_size():
    event = _event("gate")
    event["payload"]["open_interest"] = "2500"
    event["payload"]["open_interest_unit"] = "CONTRACTS"
    event["payload"]["contract_size_base"] = "0.01"
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [event],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        result = await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()
    assert result.open_interest == Decimal("25.00")


@pytest.mark.anyio
async def test_usd_notional_open_interest_is_converted_to_base_quantity():
    event = _event("okx")
    event["payload"]["open_interest"] = "2500"
    event["payload"]["open_interest_unit"] = "USD_NOTIONAL"
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [event],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        result = await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()
    assert result.open_interest == Decimal(25)


@pytest.mark.anyio
async def test_unknown_open_interest_unit_fails_closed():
    event = _event("mexc")
    del event["payload"]["open_interest_unit"]
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [event],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        with pytest.raises(FuturesMarketDataError, match="open-interest unit"):
            await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()


@pytest.mark.anyio
async def test_bybit_is_not_in_the_approved_atlas_confirmation_venue_set():
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [_event("bybit")],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        with pytest.raises(FuturesMarketDataError, match="no fresh"):
            await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()


def test_atlas_adapter_requires_readonly_bearer_token():
    with pytest.raises(ValueError, match="required"):
        AtlasFuturesEventAdapter(httpx.AsyncClient(), token="")


@pytest.mark.anyio
@pytest.mark.parametrize(("venue", "raw_symbol"), [
    ("okx", "BTC-USDT-SWAP"),
    ("kucoin", "XBTUSDTM"),
    ("gate", "BTC_USDT"),
    ("mexc", "BTC_USDT"),
])
async def test_provider_native_symbols_normalize_to_canonical_symbol(venue, raw_symbol):
    event = _event(venue)
    event["symbol"] = raw_symbol
    event["payload"]["symbol"] = raw_symbol
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [event],
               "execution_authorized": False, "risk_authorized": False}
    adapter = _adapter(payload)
    try:
        result = await adapter.fetch_overview("BTCUSDT")
    finally:
        await adapter._client.aclose()
    assert result.symbol == "BTCUSDT"
    assert result.provider == f"atlas_market_data:{venue}"
