from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import ClassVar
from urllib.parse import urlsplit

import httpx

from app.market_data.futures import FuturesMarketDataError, FuturesOverview
from app.market_data.futures_scope import normalize_futures_symbol
from app.settings import settings


class AtlasFuturesEventAdapter:
    """Read-only Futures overview adapter backed only by Atlas canonical events."""

    name = "atlas_market_data"
    timeout = 5.0
    max_event_age_seconds = 90
    approved_venues = frozenset({"bitget", "gate", "kucoin", "mexc", "okx"})
    # Units are normalized by the upstream producer from each venue's documented
    # public market-data fields. Never infer a unit from the numeric magnitude.
    approved_oi_units: ClassVar[dict[str, frozenset[str]]] = {
        "bitget": frozenset({"BASE_ASSET"}),
        "gate": frozenset({"CONTRACTS"}),
        # KuCoin OI endpoint response docs do not explicitly define this field unit.
        "kucoin": frozenset(),
        "mexc": frozenset({"CONTRACTS"}),
        "okx": frozenset({"BASE_ASSET"}),
    }

    def __init__(self, client: httpx.AsyncClient | None = None, *,
                 base_url: str | None = None, token: str | None = None) -> None:
        self._client = client
        self.base_url = (base_url or settings.atlas_market_data_url).rstrip("/")
        self.token = settings.atlas_readonly_token if token is None else token
        parsed = urlsplit(self.base_url)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed.path != "/api/v1/market-data/events" or parsed.query or parsed.fragment):
            raise ValueError("Atlas Futures adapter requires the loopback market-events endpoint")
        if len(self.token) < 32:
            raise ValueError("Atlas read-only token is required and must contain at least 32 characters")

    @staticmethod
    def _canonical_event_symbol(event: dict, payload: dict) -> str:
        venue = str(event.get("venue", "")).strip().lower()
        raw = payload.get("symbol") or payload.get("instId") or event.get("symbol")
        if not isinstance(raw, str) or not raw.strip():
            raise FuturesMarketDataError("Atlas ticker symbol provenance is missing")
        value = raw.strip().upper()
        if venue == "okx" and value.endswith("-USDT-SWAP"):
            value = value.removesuffix("-SWAP")
        elif venue == "kucoin" and value.endswith("USDTM"):
            value = value[:-1]
            if value == "XBTUSDT":
                value = "BTCUSDT"
        value = re.sub(r"[-_/]", "", value)
        try:
            return normalize_futures_symbol(value)
        except (TypeError, ValueError) as exc:
            raise FuturesMarketDataError("Atlas ticker symbol provenance mismatch") from exc

    @staticmethod
    def _decimal(payload: dict, key: str, *, positive: bool = False) -> Decimal:
        try:
            value = Decimal(str(payload[key]))
        except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
            raise FuturesMarketDataError("Atlas event is missing a valid numeric field") from exc
        if not value.is_finite() or (positive and value <= 0):
            raise FuturesMarketDataError("Atlas event contains an invalid numeric field")
        return value

    async def _read_events(self, symbol: str) -> dict:
        own_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self.timeout, trust_env=False)
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            response = await client.get(
                self.base_url,
                params={"symbol": symbol, "market_type": "PERPETUAL", "kind": "TICKER", "limit": "50"},
                headers=headers,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise FuturesMarketDataError("Atlas canonical Futures API is unavailable or invalid") from exc
        finally:
            if own_client:
                await client.aclose()
        if not isinstance(payload, dict) or payload.get("schema") != "atlas.market-events.read.v1":
            raise FuturesMarketDataError("Atlas canonical Futures response schema mismatch")
        if payload.get("symbol") != symbol or payload.get("market_type") != "PERPETUAL":
            raise FuturesMarketDataError("Atlas canonical Futures response identity mismatch")
        if payload.get("execution_authorized") is not False or payload.get("risk_authorized") is not False:
            raise FuturesMarketDataError("Atlas canonical Futures safety contract mismatch")
        self._validate_clock_authority(payload.get("clock_gate"))
        return payload

    @staticmethod
    def _validate_clock_authority(gate: dict) -> None:
        if not isinstance(gate, dict):
            raise FuturesMarketDataError("Atlas Clock Authority evidence is missing")
        consensus = gate.get("consensus")
        try:
            age = float(gate.get("cycle_age_seconds"))
            max_age = float(gate.get("max_cycle_age_seconds"))
            uncertainty = float(consensus.get("uncertainty_ms"))
            groups = consensus.get("independent_groups")
            verified_groups = consensus.get("verified_independent_groups")
            sources = consensus.get("accepted_sources")
            records = gate.get("journal_records_verified")
        except (TypeError, ValueError, OverflowError, AttributeError):
            raise FuturesMarketDataError("Atlas Clock Authority evidence is incomplete") from None
        if (
            gate.get("schema") != "atlas.clock-authority.ingestion-gate.v1"
            or gate.get("status") != "PASS_FOR_LOCAL_TIMESTAMPING"
            or gate.get("timestamp_ingestion_allowed") is not True
            or gate.get("journal_integrity") != "VALID"
            or gate.get("broken_sequence") is not None
            or gate.get("authority_policy_status") != "PASS_FOR_LOCAL_TIMESTAMPING"
            or gate.get("reasons") != []
            or not -5 <= age <= max_age or not 30 <= max_age <= 600
            or not isinstance(groups, int) or isinstance(groups, bool) or groups < 2
            or not isinstance(verified_groups, int) or isinstance(verified_groups, bool) or verified_groups < 2
            or not isinstance(sources, list) or len({x for x in sources if isinstance(x, str)}) < 2
            or not isinstance(records, int) or isinstance(records, bool) or records < 1
            or not 0 <= uncertainty <= 100
            or gate.get("pit_certified") is not False
            or gate.get("execution_authorized") is not False
            or gate.get("live_trading_enabled") is not False
        ):
            raise FuturesMarketDataError("Atlas Clock Authority ingestion gate blocked market-data consumption")

    async def fetch_overview(self, symbol: str) -> FuturesOverview:
        normalized = normalize_futures_symbol(symbol)
        payload = await self._read_events(normalized)
        rows = payload.get("events")
        if payload.get("status") != "OK" or not isinstance(rows, list):
            raise FuturesMarketDataError("Atlas canonical Futures events are unavailable")
        now = datetime.now(UTC)
        candidates = []
        for row in rows:
            if not isinstance(row, dict) or row.get("venue") not in self.approved_venues:
                continue
            if row.get("kind") != "TICKER" or row.get("is_backfill") is not False or row.get("pit_candidate") is not True:
                continue
            try:
                available_at = datetime.fromisoformat(str(row["available_at"]))
                observed_at = datetime.fromisoformat(str(row["observed_at"]))
                received_at = datetime.fromisoformat(str(row["received_at"]))
                if any(value.tzinfo is None or value.utcoffset() is None for value in (available_at, observed_at, received_at)):
                    continue
                age = (now - available_at.astimezone(UTC)).total_seconds()
                if age < -5 or age > self.max_event_age_seconds:
                    continue
                if (now - received_at.astimezone(UTC)).total_seconds() > self.max_event_age_seconds:
                    continue
                candidates.append((available_at.astimezone(UTC), row, observed_at.astimezone(UTC)))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        if not candidates:
            raise FuturesMarketDataError("Atlas has no fresh, non-backfill PIT candidate ticker")
        _, event, observed_at = max(candidates, key=lambda item: item[0])
        ticker = event.get("payload")
        if not isinstance(ticker, dict) or self._canonical_event_symbol(event, ticker) != normalized:
            raise FuturesMarketDataError("Atlas ticker symbol provenance mismatch")
        mark = self._decimal(ticker, "mark_price", positive=True)
        index = self._decimal(ticker, "index_price", positive=True)
        funding = self._decimal(ticker, "funding_rate")
        raw_open_interest = self._decimal(ticker, "open_interest", positive=True)
        oi_unit = str(ticker.get("open_interest_unit", "")).strip().upper()
        venue = str(event.get("venue", "")).lower()
        allowed_units = self.approved_oi_units.get(venue, frozenset())
        if oi_unit not in allowed_units:
            expected = ", ".join(sorted(allowed_units)) or "no supported unit"
            raise FuturesMarketDataError(
                f"Atlas {venue} open-interest unit is missing or incompatible; expected {expected}"
            )
        if oi_unit == "BASE_ASSET":
            open_interest = raw_open_interest
        else:  # CONTRACTS: the producer must attach verified per-contract base size.
            contract_size = self._decimal(ticker, "contract_size_base", positive=True)
            open_interest = raw_open_interest * contract_size
        next_raw = ticker.get("next_funding_time_ms")
        try:
            next_funding = datetime.fromtimestamp(int(next_raw) / 1000, tz=UTC) if next_raw else None
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise FuturesMarketDataError("Atlas ticker has invalid next funding timestamp") from exc
        return FuturesOverview(
            provider=f"{self.name}:{event['venue']}", market_type="linear_perpetual", symbol=normalized,
            mark_price=mark, index_price=index, funding_rate=funding, open_interest=open_interest,
            open_interest_value=open_interest * mark, next_funding_time=next_funding, observed_at=observed_at,
        )
