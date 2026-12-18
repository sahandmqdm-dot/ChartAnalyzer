from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.market_data.candle import Candle
from app.market_data.provider import MarketDataProviderError
from app.market_data.quality import validate_candle_series
from app.market_data.symbol import Symbol
from app.market_data.timeframe import Timeframe
from app.settings import settings

ATLAS_RESOLUTIONS: dict[Timeframe, str] = {
    Timeframe.M1: "1",
    Timeframe.M5: "5",
    Timeframe.M15: "15",
    Timeframe.M30: "30",
    Timeframe.H1: "60",
    Timeframe.H4: "240",
    Timeframe.H6: "360",
    Timeframe.H12: "720",
    Timeframe.D1: "D",
    Timeframe.D3: "3D",
}


class AtlasGatewaySpotAdapter:
    """Read-only Nobitex Spot candle consumer for the central Atlas gateway."""

    name = "atlas_gateway_spot"

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float = 8.0,
        clock=lambda: datetime.now(UTC),
        clock_authority_url: str | None = None,
        clock_authority_token: str | None = None,
        clock_ingestion_gate_url: str | None = None,
    ) -> None:
        self.base_url = (base_url or settings.atlas_gateway_url).rstrip("/")
        self.token = settings.atlas_gateway_token if token is None else token
        self.clock_authority_url = (
            clock_authority_url or settings.atlas_clock_authority_url
        )
        self.clock_ingestion_gate_url = (
            clock_ingestion_gate_url or settings.atlas_clock_ingestion_gate_url
        )
        self.clock_authority_token = (
            settings.atlas_clock_authority_token or settings.atlas_readonly_token
            if clock_authority_token is None else clock_authority_token
        )
        self._client = client
        self._timeout = timeout
        self._clock = clock

        parsed = urlsplit(self.base_url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("Atlas gateway URL must use loopback HTTP")
        if not isinstance(self.token, str) or len(self.token) < 32:
            raise ValueError("ATLAS_GATEWAY_TOKEN must contain at least 32 characters")
        clock_parsed = urlsplit(self.clock_authority_url)
        if (
            clock_parsed.scheme != "http"
            or clock_parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or clock_parsed.username is not None or clock_parsed.password is not None
            or clock_parsed.query or clock_parsed.fragment
            or clock_parsed.path != "/api/v1/market-data/clock-authority"
        ):
            raise ValueError("Atlas Clock Authority URL must use its loopback API route")
        gate_parsed = urlsplit(self.clock_ingestion_gate_url)
        if (
            gate_parsed.scheme != "http"
            or gate_parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or gate_parsed.username is not None or gate_parsed.password is not None
            or gate_parsed.query or gate_parsed.fragment
            or gate_parsed.path != "/api/v1/market-data/clock-authority/ingestion-gate"
        ):
            raise ValueError("Atlas Clock Authority ingestion gate URL must use its loopback API route")
        if self.clock_authority_token and len(self.clock_authority_token) < 32:
            raise ValueError("ATLAS_CLOCK_AUTHORITY_TOKEN must contain at least 32 characters")
        if timeout <= 0:
            raise ValueError("timeout must be positive")

    @staticmethod
    def _resolve_interval(interval: str) -> tuple[Timeframe, str]:
        try:
            timeframe = Timeframe(interval)
            resolution = ATLAS_RESOLUTIONS[timeframe]
        except (ValueError, KeyError) as exc:
            raise ValueError(f"Atlas Spot does not support {interval!r}") from exc
        return timeframe, resolution

    @staticmethod
    def _aware(value: datetime, name: str) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        return value.astimezone(UTC)

    async def _get(self, params: dict[str, Any]) -> dict[str, Any]:
        own_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._timeout, trust_env=False)
        try:
            clock_headers = {"Accept": "application/json"}
            if self.clock_authority_token:
                clock_headers["Authorization"] = f"Bearer {self.clock_authority_token}"
            clock_response = await client.get(
                self.clock_authority_url, headers=clock_headers, timeout=self._timeout,
            )
            clock_response.raise_for_status()
            clock = clock_response.json()
            if (
                not isinstance(clock, dict)
                or clock.get("schema") != "atlas.clock-authority.status.v1"
                or clock.get("status") != "AVAILABLE"
                or clock.get("journal_integrity") != "VALID"
                or clock.get("authority_policy_status") != "PASS_FOR_LOCAL_TIMESTAMPING"
                or clock.get("timestamp_ingestion_allowed") is not True
                or not isinstance(clock.get("consensus"), dict)
                or clock["consensus"].get("status") != "CONSENSUS"
                or clock.get("pit_certified") is not False
                or clock.get("execution_authorized") is not False
                or clock.get("live_trading_enabled") is not False
            ):
                raise MarketDataProviderError(
                    "Atlas Clock Authority blocked timestamp ingestion"
                )

            gate_response = await client.get(
                self.clock_ingestion_gate_url,
                headers=clock_headers,
                timeout=self._timeout,
            )
            gate_response.raise_for_status()
            gate = gate_response.json()
            consensus = gate.get("consensus") if isinstance(gate, dict) else None
            try:
                cycle_age = float(gate.get("cycle_age_seconds"))
                max_cycle_age = float(gate.get("max_cycle_age_seconds"))
                uncertainty = float(consensus.get("uncertainty_ms"))
            except (TypeError, ValueError, OverflowError, AttributeError):
                cycle_age = max_cycle_age = uncertainty = float("nan")
            try:
                independent_groups = gate.get("consensus", {}).get("independent_groups")
                verified_groups = gate.get("consensus", {}).get("verified_independent_groups")
                accepted_sources = gate.get("consensus", {}).get("accepted_sources")
                journal_records = gate.get("journal_records_verified")
            except AttributeError:
                independent_groups = verified_groups = journal_records = None
                accepted_sources = None
            if (
                not isinstance(gate, dict)
                or gate.get("schema") != "atlas.clock-authority.ingestion-gate.v1"
                or gate.get("status") != "PASS_FOR_LOCAL_TIMESTAMPING"
                or gate.get("timestamp_ingestion_allowed") is not True
                or gate.get("journal_integrity") != "VALID"
                or gate.get("broken_sequence") is not None
                or isinstance(journal_records, bool)
                or not isinstance(journal_records, int)
                or journal_records < 1
                or gate.get("authority_policy_status") != "PASS_FOR_LOCAL_TIMESTAMPING"
                or gate.get("reasons") != []
                or not isfinite(cycle_age)
                or not isfinite(max_cycle_age)
                or cycle_age < -5.0
                or cycle_age > max_cycle_age
                or not 30.0 <= max_cycle_age <= 600.0
                or isinstance(independent_groups, bool)
                or not isinstance(independent_groups, int)
                or independent_groups < 2
                or isinstance(verified_groups, bool)
                or not isinstance(verified_groups, int)
                or verified_groups < 2
                or not isinstance(accepted_sources, list)
                or len(set(item for item in accepted_sources if isinstance(item, str))) < 2
                or not isfinite(uncertainty)
                or uncertainty > 100.0
                or gate.get("pit_certified") is not False
                or gate.get("execution_authorized") is not False
                or gate.get("live_trading_enabled") is not False
            ):
                raise MarketDataProviderError(
                    "Atlas Clock Authority ingestion gate blocked timestamp ingestion"
                )

            market_params = dict(params)
            market_params["require_clock_authority"] = "true"
            response = await client.get(
                f"{self.base_url}/v1/candles",
                params=market_params,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self.token}",
                    "User-Agent": "ChartAnalyzer-Atlas-ReadOnly/1.0",
                },
            )
            response.raise_for_status()
            payload = response.json()
        except MarketDataProviderError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise MarketDataProviderError(
                "Atlas Clock Authority or market-data gateway unavailable/invalid"
            ) from exc
        finally:
            if own_client:
                await client.aclose()

        if not isinstance(payload, dict):
            raise MarketDataProviderError("Atlas gateway response schema invalid")
        return payload

    def _parse_payload(
        self,
        payload: dict[str, Any],
        *,
        symbol: str,
        resolution: str,
        timeframe: Timeframe,
        require_fresh: bool,
    ) -> list[Candle]:
        if (
            payload.get("schema_version") != "atlas.market-data.v1"
            or payload.get("price_unit_schema_version") != "atlas.price-units.v1"
            or payload.get("venue_id") != "nobitex"
            or payload.get("product_type") != "SPOT"
            or payload.get("symbol") != symbol
            or payload.get("resolution") != resolution
            or payload.get("read_only") is not True
            or payload.get("live_trading_enabled") is not False
            or payload.get("risk_authorized") is not False
            or payload.get("order_submission_enabled") is not False
        ):
            raise MarketDataProviderError("Atlas gateway identity or safety contract mismatch")

        if payload.get("count", 0) == 0:
            return []
        if payload.get("quality") != "HEALTHY":
            raise MarketDataProviderError("Atlas gateway market data is DEGRADED")
        if payload.get("provenance_status") != "PIT_ELIGIBLE":
            raise MarketDataProviderError("Atlas gateway candle provenance is not PIT eligible")
        if payload.get("point_in_time_eligible") is not True:
            raise MarketDataProviderError("Atlas gateway PIT eligibility gate failed")
        if payload.get("clock_authority_lineage_verified") is not True:
            raise MarketDataProviderError("Atlas gateway Clock Authority ingestion lineage is unverified")
        rows = payload.get("candles")
        if not isinstance(rows, list) or payload.get("count") != len(rows) or not rows:
            raise MarketDataProviderError("Atlas gateway candle list/count is invalid")
        if not all(isinstance(row, dict) for row in rows):
            raise MarketDataProviderError("Atlas gateway candle rows are invalid")
        expected_row_keys = [row.get("source_row_key") for row in rows]
        evidence = payload.get("evidence")
        if not isinstance(evidence, dict) or evidence.get("point_in_time_eligible") is not True:
            raise MarketDataProviderError("Atlas gateway evidence envelope is missing")
        clock_lineage = evidence.get("clock_authority_lineage")
        if not isinstance(clock_lineage, list) or not clock_lineage:
            raise MarketDataProviderError("Atlas gateway Clock Authority evidence is missing")
        clock_cycle_ids = {
            item.get("cycle_id") for item in clock_lineage
            if isinstance(item, dict) and isinstance(item.get("cycle_id"), str)
        }
        if not clock_cycle_ids or not all(
            row.get("clock_authority_lineage_verified") is True
            and row.get("clock_authority_cycle_id") in clock_cycle_ids
            for row in rows
        ):
            raise MarketDataProviderError("Atlas gateway candle Clock Authority lineage mismatch")
        if any(
            not isinstance(item, dict)
            or not isinstance(item.get("uncertainty_ms"), (int, float))
            or not isfinite(float(item.get("uncertainty_ms")))
            or float(item.get("uncertainty_ms")) > 100.0
            or not isinstance(item.get("independent_groups"), int)
            or item.get("independent_groups") < 2
            or not isinstance(item.get("journal_records_verified"), int)
            or item.get("journal_records_verified") < 1
            or not isinstance(item.get("gate_payload_sha256"), str)
            or len(item.get("gate_payload_sha256")) != 64
            for item in clock_lineage
        ):
            raise MarketDataProviderError("Atlas gateway Clock Authority proof quality is invalid")
        if (
            evidence.get("feed_kind") != "OHLCV"
            or evidence.get("source") != "nobitex.public.api"
            or evidence.get("status") != "ACCEPTED"
            or evidence.get("timestamp_basis") != "EXCHANGE_EVENT"
            or evidence.get("independence_group") != f"nobitex:spot:{symbol}:candles"
            or evidence.get("source_row_keys") != expected_row_keys
            or not isinstance(evidence.get("evidence_id"), str)
            or not evidence.get("evidence_id")
            or not isinstance(evidence.get("snapshot_id"), str)
            or not evidence.get("snapshot_id")
        ):
            raise MarketDataProviderError("Atlas gateway evidence identity is invalid")

        freshness = payload.get("freshness_status")
        if require_fresh and freshness != "FRESH":
            raise MarketDataProviderError("Atlas gateway latest candle is stale")
        if not require_fresh and freshness not in {"FRESH", "NOT_APPLICABLE_HISTORICAL"}:
            raise MarketDataProviderError("Atlas gateway historical range quality is invalid")

        canonical_payload = json.dumps(
            rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        )
        payload_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
        if evidence.get("payload_sha256") != payload_hash:
            raise MarketDataProviderError("Atlas gateway candle payload hash mismatch")
        if evidence.get("source_timestamp_ms") != rows[-1].get("timestamp_ms"):
            raise MarketDataProviderError("Atlas gateway evidence source clock mismatch")
        if evidence.get("received_at_ms") != max(row.get("first_observed_at_ms", 0) for row in rows):
            raise MarketDataProviderError("Atlas gateway first-availability clock mismatch")
        if evidence.get("processed_at_ms") != max(row.get("processed_at_ms", 0) for row in rows):
            raise MarketDataProviderError("Atlas gateway processing clock mismatch")

        now = self._aware(self._clock(), "adapter clock")
        candles: list[Candle] = []
        try:
            for row in rows:
                if not isinstance(row, dict):
                    raise TypeError("candle row is not an object")
                timestamp_ms = row["timestamp_ms"]
                received_ms = row["received_at_ms"]
                processed_ms = row["processed_at_ms"]
                observed_ms = row["observed_at_ms"]
                available_ms = row["available_at_ms"]
                first_observed_ms = row["first_observed_at_ms"]
                row_key = row["source_row_key"]
                if (
                    isinstance(timestamp_ms, bool) or not isinstance(timestamp_ms, int)
                    or isinstance(received_ms, bool) or not isinstance(received_ms, int)
                    or isinstance(processed_ms, bool) or not isinstance(processed_ms, int)
                    or isinstance(observed_ms, bool) or not isinstance(observed_ms, int)
                    or isinstance(available_ms, bool) or not isinstance(available_ms, int)
                    or isinstance(first_observed_ms, bool) or not isinstance(first_observed_ms, int)
                    or timestamp_ms <= 0 or received_ms <= 0 or processed_ms < received_ms
                    or timestamp_ms > received_ms or observed_ms != timestamp_ms
                    or available_ms < observed_ms or available_ms > received_ms
                    or available_ms > processed_ms or first_observed_ms != available_ms
                    or row.get("provider") != "nobitex.public.api"
                    or row.get("origin") != "LIVE_RESPONSE"
                    or row.get("lineage_verified") is not True
                    or row.get("provenance_verified") is not True
                    or row.get("clock_authority_lineage_verified") is not True
                    or row.get("clock_authority_cycle_id") not in clock_cycle_ids
                    or isinstance(row.get("clock_authority_uncertainty_ms"), bool)
                    or not isinstance(row.get("clock_authority_uncertainty_ms"), (int, float))
                    or not isfinite(float(row.get("clock_authority_uncertainty_ms")))
                    or float(row.get("clock_authority_uncertainty_ms")) > 100.0
                    or isinstance(row.get("clock_authority_independent_groups"), bool)
                    or not isinstance(row.get("clock_authority_independent_groups"), int)
                    or row.get("clock_authority_independent_groups") < 2
                    or isinstance(row.get("clock_authority_journal_records_verified"), bool)
                    or not isinstance(row.get("clock_authority_journal_records_verified"), int)
                    or row.get("clock_authority_journal_records_verified") < 1
                    or not isinstance(row.get("clock_authority_gate_sha256"), str)
                    or len(row.get("clock_authority_gate_sha256")) != 64
                    or not isinstance(row_key, str)
                    or row_key != hashlib.sha256(
                        f"nobitex|{symbol}|{resolution}|{timestamp_ms // 1000}".encode()
                    ).hexdigest()
                ):
                    raise ValueError("candle source-row lineage or clocks invalid")
                observed_at = datetime.fromisoformat(row["observed_at"])
                available_at = datetime.fromisoformat(row["available_at"])
                if (
                    observed_at.tzinfo is None or observed_at.utcoffset() is None
                    or available_at.tzinfo is None or available_at.utcoffset() is None
                    or int(observed_at.timestamp() * 1000) != observed_ms
                    or int(available_at.timestamp() * 1000) != available_ms
                    or available_at < observed_at
                ):
                    raise ValueError("candle ISO provenance clocks invalid")
                if symbol.endswith("IRT"):
                    expected_contract = {
                        "schema_version": "atlas.price-units.v1",
                        "price_unit": "IRT_TOMAN",
                        "quote_unit": "IRR",
                        "source_price_unit": "TOMAN",
                        "normalization": "TOMAN_TO_IRR_X10",
                        "multiplier": "10",
                    }
                    multiplier = Decimal(10)
                elif symbol.endswith("USDT"):
                    expected_contract = {
                        "schema_version": "atlas.price-units.v1",
                        "price_unit": "USDT",
                        "quote_unit": "USDT",
                        "source_price_unit": "USDT",
                        "normalization": "IDENTITY",
                        "multiplier": "1",
                    }
                    multiplier = Decimal(1)
                else:
                    raise ValueError("unsupported quote unit")
                if row.get("price_unit_contract") != expected_contract:
                    raise ValueError("candle price-unit contract invalid")
                canonical_prices = row.get("canonical_prices")
                if not isinstance(canonical_prices, dict) or set(canonical_prices) != {
                    "open", "high", "low", "close"
                }:
                    raise ValueError("canonical candle prices missing")
                for field in ("open", "high", "low", "close"):
                    source_value = Decimal(str(row[field]))
                    canonical_value = Decimal(str(canonical_prices[field]))
                    if (
                        not source_value.is_finite() or source_value <= 0
                        or not canonical_value.is_finite() or canonical_value <= 0
                        or canonical_value != source_value * multiplier
                    ):
                        raise ValueError("canonical candle price does not match source unit")
                open_time = datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
                close_time = open_time + timedelta(seconds=timeframe.seconds, milliseconds=-1)
                candles.append(Candle(
                    timestamp=open_time,
                    close_time=close_time,
                    is_closed=close_time < now,
                    open=Decimal(str(canonical_prices["open"])),
                    high=Decimal(str(canonical_prices["high"])),
                    low=Decimal(str(canonical_prices["low"])),
                    close=Decimal(str(canonical_prices["close"])),
                    volume=row["volume"],
                ))
        except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError) as exc:
            raise MarketDataProviderError("Atlas gateway candle payload is invalid") from exc

        return validate_candle_series(candles) if candles else []

    async def fetch_ohlcv(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        limit: int = 500,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> list[Candle]:
        normalized_symbol = str(Symbol(symbol))
        timeframe, resolution = self._resolve_interval(interval)
        if isinstance(limit, bool) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        params: dict[str, Any] = {
            "symbol": normalized_symbol, "resolution": resolution, "limit": limit,
        }
        normalized_start = self._aware(start_time, "start_time") if start_time is not None else None
        normalized_end = self._aware(end_time, "end_time") if end_time is not None else None
        if normalized_start is not None:
            params["start_ms"] = int(normalized_start.timestamp() * 1000)
        if normalized_end is not None:
            params["end_ms"] = int(normalized_end.timestamp() * 1000)
        if normalized_start is not None and normalized_end is not None and normalized_start > normalized_end:
            raise ValueError("start_time must be <= end_time")
        payload = await self._get(params)
        return self._parse_payload(
            payload, symbol=normalized_symbol, resolution=resolution,
            timeframe=timeframe, require_fresh=start_time is None and end_time is None,
        )[-limit:]

    async def fetch_historical_ohlcv(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        start_time: datetime,
        end_time: datetime,
        page_limit: int = 1000,
        max_candles: int = 10_000,
    ) -> list[Candle]:
        normalized_symbol = str(Symbol(symbol))
        timeframe, resolution = self._resolve_interval(interval)
        start = self._aware(start_time, "start_time")
        end = self._aware(end_time, "end_time")
        if start > end:
            raise ValueError("start_time must be <= end_time")
        if isinstance(page_limit, bool) or not 1 <= page_limit <= 1000:
            raise ValueError("page_limit must be between 1 and 1000")
        if isinstance(max_candles, bool) or not 1 <= max_candles <= 10_000:
            raise ValueError("max_candles must be between 1 and 10000")

        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        before_ms: int | None = None
        collected: dict[datetime, Candle] = {}
        previous_oldest: int | None = None

        for _ in range(page_limit):
            params: dict[str, Any] = {
                "symbol": normalized_symbol, "resolution": resolution,
                "limit": min(1000, max_candles - len(collected)),
                "start_ms": start_ms, "end_ms": end_ms,
            }
            if before_ms is not None:
                params["before_ms"] = before_ms
            payload = await self._get(params)
            page = self._parse_payload(
                payload, symbol=normalized_symbol, resolution=resolution,
                timeframe=timeframe, require_fresh=False,
            )
            if not page:
                break
            oldest_ms = int(page[0].timestamp.timestamp() * 1000)
            if previous_oldest is not None and oldest_ms >= previous_oldest:
                raise MarketDataProviderError("Atlas gateway pagination made no backward progress")
            previous_oldest = oldest_ms
            for candle in page:
                if start <= candle.timestamp <= end:
                    collected[candle.timestamp] = candle
            if oldest_ms <= start_ms or len(collected) >= max_candles:
                break
            if payload.get("has_more") is not True:
                break
            before_ms = oldest_ms

        result = sorted(collected.values(), key=lambda candle: candle.timestamp)
        if len(result) > max_candles:
            result = result[-max_candles:]
        return validate_candle_series(result) if result else []
