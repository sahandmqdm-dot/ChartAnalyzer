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
                    "funding_rate": "0.0001", "open_interest": "25", "next_funding_time_ms": None},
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
        return httpx.Response(200, json=payload)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AtlasFuturesEventAdapter(client, token="t" * 40)


@pytest.mark.anyio
async def test_atlas_futures_overview_uses_fresh_canonical_ticker() -> None:
    payload = {"schema": "atlas.market-events.read.v1", "status": "OK", "symbol": "BTCUSDT",
               "market_type": "PERPETUAL", "events": [_event("bitget"), _event("bybit", age_seconds=3)],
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
