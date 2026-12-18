"""Read-only verifier and descriptive analyzer for APEX immutable snapshots.

This module never fetches market data. It only accepts the exact serialized
InputSnapshot envelope produced by APEX and verifies its identity and lineage.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

SHARED_SCHEMA = "apex.shared-market.v1"
KEY_PATTERN = re.compile(r"^(?P<base>[A-Za-z_][A-Za-z0-9_]*)(?:\[\d+\])?$")


class SnapshotContractError(ValueError):
    """APEX snapshot envelope or evidence violates the shared contract."""


@dataclass(frozen=True, slots=True)
class VerifiedAPEXSnapshot:
    snapshot_id: str
    snapshot_content_hash: str
    symbol: str
    provider: str
    domain: str
    timeframe: str
    as_of: datetime
    created_at: datetime
    payload: dict[str, Any]
    inputs: tuple[dict[str, Any], ...]


def _parse_time(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise SnapshotContractError(f"{label} is missing")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise SnapshotContractError(f"{label} is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise SnapshotContractError(f"{label} must be timezone-aware")
    return parsed


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise SnapshotContractError("snapshot contains non-canonical JSON values") from exc


def _decimal(value: Any, label: str, *, positive: bool = False) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SnapshotContractError(f"{label} is not a valid decimal") from exc
    if not result.is_finite() or (positive and result <= 0):
        raise SnapshotContractError(f"{label} is non-finite or outside its allowed range")
    return result


def verify_apex_snapshot(envelope: Mapping[str, Any]) -> VerifiedAPEXSnapshot:
    """Verify APEX identity hash, PIT inputs, Atlas source manifest and candle scope."""
    if not isinstance(envelope, Mapping):
        raise SnapshotContractError("snapshot envelope must be an object")
    snapshot_id = envelope.get("snapshot_id")
    symbol = envelope.get("symbol")
    domain = envelope.get("domain")
    timeframe = envelope.get("timeframe")
    schema_version = envelope.get("schema_version")
    payload_json = envelope.get("payload_json")
    raw_inputs = envelope.get("inputs")
    if not all(isinstance(item, str) and item.strip() for item in (
        snapshot_id, symbol, domain, timeframe, schema_version
    )):
        raise SnapshotContractError("snapshot identity or scope is incomplete")
    if schema_version != SHARED_SCHEMA:
        raise SnapshotContractError("unsupported APEX shared snapshot schema")
    if domain != "CRYPTO_FUTURES":
        raise SnapshotContractError("only CRYPTO_FUTURES snapshots are supported")
    if not isinstance(payload_json, str) or not payload_json:
        raise SnapshotContractError("payload_json is missing")
    if len(payload_json) > 12_000_000:
        raise SnapshotContractError("payload_json exceeds the integration size limit")
    if not isinstance(raw_inputs, list) or len(raw_inputs) > 20_100:
        raise SnapshotContractError("snapshot inputs are missing or exceed the size limit")

    try:
        payload = json.loads(payload_json)
    except json.JSONDecodeError as exc:
        raise SnapshotContractError("payload_json is invalid") from exc
    if not isinstance(payload, dict) or _canonical_json(payload) != payload_json:
        raise SnapshotContractError("payload_json is not a canonical object")
    as_of = _parse_time(envelope.get("as_of"), "as_of")
    created_at = _parse_time(envelope.get("created_at"), "created_at")
    if created_at < as_of:
        raise SnapshotContractError("created_at precedes as_of")

    input_ids: set[str] = set()
    identity_inputs: list[dict[str, str]] = []
    normalized_inputs: list[dict[str, Any]] = []
    for index, item in enumerate(raw_inputs):
        if not isinstance(item, dict):
            raise SnapshotContractError(f"inputs[{index}] must be an object")
        input_id, key, source = item.get("input_id"), item.get("key"), item.get("source")
        if not all(isinstance(value, str) and value.strip() for value in (input_id, key, source)):
            raise SnapshotContractError(f"inputs[{index}] identity is incomplete")
        if input_id in input_ids:
            raise SnapshotContractError("duplicate snapshot input ID")
        input_ids.add(input_id)
        if key not in payload:
            raise SnapshotContractError(f"{key}: snapshot input key is absent from payload")
        observed_at = _parse_time(item.get("observed_at"), f"{key}.observed_at")
        available_at = _parse_time(item.get("available_at"), f"{key}.available_at")
        if available_at < observed_at:
            raise SnapshotContractError(f"{key}: available_at precedes observed_at")
        if max(observed_at, available_at) > as_of:
            raise SnapshotContractError(f"{key}: point-in-time cutoff violation")
        identity_inputs.append({
            "input_id": input_id,
            "key": key,
            "source": source,
            "observed_at": observed_at.isoformat(),
            "available_at": available_at.isoformat(),
        })
        normalized_inputs.append({
            "input_id": input_id, "key": key, "source": source,
            "observed_at": observed_at, "available_at": available_at,
        })

    identity = {
        "schema_version": schema_version,
        "symbol": symbol,
        "domain": domain,
        "timeframe": timeframe,
        "as_of": as_of.isoformat(),
        "created_at": created_at.isoformat(),
        "payload": payload,
        "inputs": identity_inputs,
    }
    calculated_id = hashlib.sha256(_canonical_json(identity).encode("utf-8")).hexdigest()
    if calculated_id != snapshot_id:
        raise SnapshotContractError("APEX snapshot identity hash mismatch")

    required = {"mark_price", "index_price", "funding_rate", "open_interest", "candles"}
    if not required.issubset(payload):
        raise SnapshotContractError("shared futures payload is incomplete")
    _decimal(payload["mark_price"], "mark_price", positive=True)
    _decimal(payload["index_price"], "index_price", positive=True)
    _decimal(payload["funding_rate"], "funding_rate")
    _decimal(payload["open_interest"], "open_interest")
    if _decimal(payload["open_interest"], "open_interest") < 0:
        raise SnapshotContractError("open_interest cannot be negative")
    candles = payload["candles"]
    if not isinstance(candles, list) or not candles or len(candles) > 10_000:
        raise SnapshotContractError("shared snapshot candle count is missing or exceeds the limit")
    for index, candle in enumerate(candles):
        if not isinstance(candle, dict):
            raise SnapshotContractError(f"candles[{index}] is invalid")
        if str(candle.get("symbol", "")).upper() != symbol.upper():
            raise SnapshotContractError(f"candles[{index}] symbol mismatch")
        if candle.get("timeframe") != timeframe:
            raise SnapshotContractError(f"candles[{index}] timeframe mismatch")
        if not isinstance(candle.get("source"), str) or not candle["source"].strip():
            raise SnapshotContractError(f"candles[{index}] source is missing")
        candle_time = _parse_time(candle.get("timestamp"), f"candles[{index}].timestamp")
        if candle_time > as_of:
            raise SnapshotContractError(f"candles[{index}] timestamp is after as_of")
        opening, high, low, close, volume = (
            _decimal(candle.get(name), f"candles[{index}].{name}", positive=name != "volume")
            for name in ("open", "high", "low", "close", "volume")
        )
        if volume < 0 or high < max(opening, close, low) or low > min(opening, close, high):
            raise SnapshotContractError(f"candles[{index}] OHLCV bounds are invalid")

    source_manifest = payload.get("_source_manifest")
    if not isinstance(source_manifest, dict):
        raise SnapshotContractError("Atlas source manifest is missing")
    source_evidence = source_manifest.get("evidence")
    source_hash = source_manifest.get("source_content_hash")
    source_scope = source_manifest.get("scope")
    if source_manifest.get("source_schema") != "atlas.evidence.v2":
        raise SnapshotContractError("unsupported Atlas source manifest schema")
    if not isinstance(source_scope, dict):
        raise SnapshotContractError("Atlas source scope is missing")
    provider = source_scope.get("provider")
    if not isinstance(provider, str) or not provider.strip():
        raise SnapshotContractError("Atlas source provider is missing")
    if "binance" in provider.lower():
        raise SnapshotContractError("Binance provider is prohibited by project policy")
    if (
        source_scope.get("symbol") != symbol
        or source_scope.get("domain") != domain
        or source_scope.get("timeframe") != timeframe
        or _parse_time(source_scope.get("as_of"), "Atlas source as_of") != as_of
    ):
        raise SnapshotContractError("Atlas source scope differs from APEX snapshot scope")
    if not isinstance(source_hash, str) or len(source_hash) != 64:
        raise SnapshotContractError("Atlas source manifest hash is missing")
    try:
        int(source_hash, 16)
    except ValueError as exc:
        raise SnapshotContractError("Atlas source manifest hash is invalid") from exc
    if not isinstance(source_evidence, list) or len(source_evidence) > 20_100:
        raise SnapshotContractError("Atlas source evidence list is missing or exceeds the size limit")

    original_payload = {key: value for key, value in payload.items() if key != "_source_manifest"}
    atlas_document = {
        "schema_version": "atlas.evidence.v2",
        "scope": source_scope,
        "payload": original_payload,
        "evidence": source_evidence,
    }
    calculated_source_hash = hashlib.sha256(
        _canonical_json(atlas_document).encode("utf-8")
    ).hexdigest()
    if calculated_source_hash != source_hash:
        raise SnapshotContractError("Atlas source manifest content hash mismatch")

    inputs_by_id = {item["input_id"]: item for item in normalized_inputs}
    evidence_ids: set[str] = set()
    evidence_keys: set[str] = set()
    source_event_ids: set[str] = set()
    expected_evidence_keys = {"mark_price", "index_price", "funding_rate", "open_interest"}
    expected_evidence_keys.update(f"candles[{index}]" for index in range(len(candles)))
    risk_tiers = payload.get("risk_tiers", [])
    if not isinstance(risk_tiers, list):
        raise SnapshotContractError("risk_tiers must be a list")
    expected_evidence_keys.update(
        f"risk_tiers[{index}]" for index in range(len(risk_tiers))
    )
    for context_key in ("contract_spec", "order_book"):
        if context_key in payload:
            if not isinstance(payload[context_key], dict):
                raise SnapshotContractError(f"{context_key} must be an object")
            expected_evidence_keys.add(context_key)
    if "contract_spec" in payload:
        spec = payload["contract_spec"]
        if not isinstance(spec, dict):
            raise SnapshotContractError("contract_spec must be an object")
        if (
            spec.get("quote_coin") != "USDT"
            or spec.get("symbol_type") != "perpetual"
            or spec.get("symbol_status") != "normal"
            or spec.get("symbol") != symbol.replace("-USDT-SWAP", "USDT")
        ):
            raise SnapshotContractError("contract_spec identity/status invalid")
        for field in ("size_multiplier", "minimum_trade_quantity", "price_step", "max_leverage"):
            _decimal(spec.get(field), f"contract_spec.{field}", positive=True)
        for field in ("maker_fee_rate_reference", "taker_fee_rate_reference"):
            if _decimal(spec.get(field), f"contract_spec.{field}") < 0:
                raise SnapshotContractError(f"contract_spec.{field} cannot be negative")
        if spec.get("fee_rate_scope") != "EXCHANGE_CONTRACT_REFERENCE_NOT_ACCOUNT_EFFECTIVE":
            raise SnapshotContractError("contract_spec fee scope is ambiguous")
        _parse_time(spec.get("as_of"), "contract_spec.as_of")
    if "order_book" in payload:
        book = payload["order_book"]
        if not isinstance(book, dict):
            raise SnapshotContractError("order_book must be an object")
        bid = _decimal(book.get("best_bid"), "order_book.best_bid", positive=True)
        ask = _decimal(book.get("best_ask"), "order_book.best_ask", positive=True)
        _decimal(book.get("best_bid_size"), "order_book.best_bid_size", positive=True)
        _decimal(book.get("best_ask_size"), "order_book.best_ask_size", positive=True)
        spread = _decimal(book.get("spread"), "order_book.spread", positive=True)
        spread_bps = _decimal(book.get("spread_bps"), "order_book.spread_bps", positive=True)
        expected_spread_bps = spread / ((ask + bid) / Decimal(2)) * Decimal(10000)
        if (
            ask <= bid or spread != ask - bid
            or abs(spread_bps - expected_spread_bps) > Decimal("0.000001")
        ):
            raise SnapshotContractError("order_book spread/cross validation failed")
        _parse_time(book.get("matching_engine_timestamp"), "order_book.matching_engine_timestamp")
    for index, evidence in enumerate(source_evidence):
        if not isinstance(evidence, dict):
            raise SnapshotContractError(f"source evidence[{index}] is invalid")
        evidence_id = evidence.get("evidence_id")
        key = evidence.get("key")
        source = evidence.get("source")
        if not isinstance(evidence_id, str) or not evidence_id or evidence_id in evidence_ids:
            raise SnapshotContractError("duplicate or missing source evidence ID")
        if not isinstance(key, str) or key in evidence_keys:
            raise SnapshotContractError("duplicate or missing source evidence key")
        evidence_ids.add(evidence_id)
        evidence_keys.add(key)
        if not isinstance(source, str) or not source.strip() or source != source.strip():
            raise SnapshotContractError(f"{key}: evidence source is invalid")
        if source.lower() != provider.lower():
            raise SnapshotContractError(f"{key}: evidence provider differs from Atlas scope")
        input_item = inputs_by_id.get(evidence_id)
        if input_item is None:
            raise SnapshotContractError("source evidence and APEX snapshot inputs do not match")
        key_match = KEY_PATTERN.fullmatch(key)
        if (
            key_match is None
            or key_match.group("base") != input_item["key"]
            or source != input_item["source"]
        ):
            raise SnapshotContractError(f"{key}: evidence lineage differs from APEX input")
        if evidence.get("timestamp_precision") not in {"s", "ms", "us", "ns"}:
            raise SnapshotContractError(f"{key}: timestamp precision is invalid")
        if evidence.get("origin") not in {"LIVE_RESPONSE", "BACKFILL", "UNKNOWN"}:
            raise SnapshotContractError(f"{key}: source evidence origin is missing or invalid")
        source_event_id = evidence.get("source_event_id")
        if not isinstance(source_event_id, str) or not source_event_id.strip():
            raise SnapshotContractError(f"{key}: source event/row key is missing")
        if source_event_id != source_event_id.strip() or source_event_id in source_event_ids:
            raise SnapshotContractError("duplicate or malformed source event/row identity")
        source_event_ids.add(source_event_id)
        raw_hash = evidence.get("raw_payload_hash")
        if not isinstance(raw_hash, str) or len(raw_hash) != 64:
            raise SnapshotContractError(f"{key}: raw payload hash is missing")
        try:
            int(raw_hash, 16)
        except ValueError as exc:
            raise SnapshotContractError(f"{key}: raw payload hash is invalid") from exc
        observed = _parse_time(evidence.get("observed_at"), f"{key}.evidence.observed_at")
        available = _parse_time(evidence.get("available_at"), f"{key}.evidence.available_at")
        received = _parse_time(evidence.get("received_at"), f"{key}.evidence.received_at")
        if available < observed or received < available:
            raise SnapshotContractError(f"{key}: evidence clocks are out of order")
        if max(observed, available, received) > as_of:
            raise SnapshotContractError(f"{key}: received evidence is after as_of")
        if observed != input_item["observed_at"] or available != input_item["available_at"]:
            raise SnapshotContractError(f"{key}: source evidence clocks differ from APEX inputs")

    for context_key, timestamp_field in (
        ("contract_spec", "as_of"),
        ("order_book", "matching_engine_timestamp"),
    ):
        if context_key not in payload:
            continue
        context_time = _parse_time(
            payload[context_key].get(timestamp_field),
            f"{context_key}.{timestamp_field}",
        )
        if context_time > as_of:
            raise SnapshotContractError(
                f"{context_key}.{timestamp_field} is after as_of"
            )
        context_evidence = next(
            (item for item in source_evidence if item.get("key") == context_key),
            None,
        )
        if context_evidence is None:
            raise SnapshotContractError(f"{context_key}: timestamp evidence is missing")
        received_at = _parse_time(
            context_evidence.get("received_at"),
            f"{context_key}.received_at",
        )
        if context_time > received_at:
            raise SnapshotContractError(
                f"{context_key}.{timestamp_field} is after evidence receipt"
            )

    if evidence_ids != input_ids:
        raise SnapshotContractError("source evidence and APEX snapshot inputs do not match")
    if evidence_keys != expected_evidence_keys:
        raise SnapshotContractError("Atlas source evidence coverage is incomplete")

    for index, candle in enumerate(candles):
        if candle["source"].lower() != provider.lower():
            raise SnapshotContractError(f"candles[{index}] provider differs from Atlas scope")

    content_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
    return VerifiedAPEXSnapshot(
        snapshot_id=snapshot_id,
        snapshot_content_hash=content_hash,
        symbol=symbol,
        provider=provider,
        domain=domain,
        timeframe=timeframe,
        as_of=as_of,
        created_at=created_at,
        payload=payload,
        inputs=tuple(normalized_inputs),
    )


def analyze_verified_snapshot(snapshot: VerifiedAPEXSnapshot) -> dict[str, Any]:
    """Return descriptive candle/derivatives context; never emits a trade action."""
    candles = snapshot.payload["candles"]
    closes = [_decimal(item["close"], "candle.close", positive=True) for item in candles]
    volumes = [_decimal(item["volume"], "candle.volume") for item in candles]
    price_change_pct = None
    if len(closes) >= 2 and closes[0] > 0:
        price_change_pct = (closes[-1] - closes[0]) / closes[0] * Decimal(100)
    return {
        "snapshot_id": snapshot.snapshot_id,
        "snapshot_content_hash": snapshot.snapshot_content_hash,
        "symbol": snapshot.symbol,
        "provider": snapshot.provider,
        "domain": snapshot.domain,
        "timeframe": snapshot.timeframe,
        "as_of": snapshot.as_of.isoformat(),
        "candle_count": len(candles),
        "latest_close": format(closes[-1], "f"),
        "price_change_pct": (
            format(price_change_pct, "f") if price_change_pct is not None else None
        ),
        "volume_sum": format(sum(volumes, Decimal(0)), "f"),
        "mark_price": str(snapshot.payload["mark_price"]),
        "index_price": str(snapshot.payload["index_price"]),
        "funding_rate": str(snapshot.payload["funding_rate"]),
        "open_interest": str(snapshot.payload["open_interest"]),
        "derivatives_history_status": "insufficient_history_single_snapshot_only",
        "trade_action": None,
        "execution_mode": "READ_ONLY_RESEARCH",
        "execution_authorized": False,
        "order_routes_available": False,
    }



def build_engine_submission(
    snapshot: VerifiedAPEXSnapshot,
    analysis: dict[str, Any],
) -> dict[str, Any]:
    """Build a conservative APEX-compatible WAIT submission from source rows."""
    engine_id = "chartanalyzer"
    engine_version = "chartanalyzer-snapshot-adapter/1.0"
    evidence_schema = "chartanalyzer.evidence/1"
    manifest = snapshot.payload["_source_manifest"]
    source_rows = manifest["evidence"]
    evidence: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []

    for row in source_rows:
        key = row["key"]
        base_match = KEY_PATTERN.fullmatch(key)
        base_key = base_match.group("base")
        value: Any
        family = "PRICE_ACTION" if base_key == "candles" else "DERIVATIVES"
        if base_key == "candles":
            index = int(key[key.index("[") + 1 : -1])
            candle = snapshot.payload["candles"][index]
            value = candle["close"]
            summary = f"ChartAnalyzer price-series input {key}; close={value}"
        elif base_key == "risk_tiers":
            index = int(key[key.index("[") + 1 : -1])
            value = _canonical_json(snapshot.payload["risk_tiers"][index])
            summary = f"ChartAnalyzer risk-tier context {key}"
        else:
            value = snapshot.payload[base_key]
            summary = f"ChartAnalyzer derivative context {base_key}={value}"

        evidence.append({
            "evidence_id": row["evidence_id"],
            "family": family,
            "source": row["source"],
            "observed_at": row["observed_at"],
            "available_at": row["available_at"],
            "source_row_key": row["source_event_id"],
            "provenance_verified": True,
            "origin": row["origin"],
            "summary": summary,
            "value": str(value),
        })
        provenance.append({
            "evidence_id": row["evidence_id"],
            "provider": row["source"],
            "source_row_key": row["source_event_id"],
            "observed_at": row["observed_at"],
            "available_at": row["available_at"],
            "received_at": row["received_at"],
            "engine_id": engine_id,
            "engine_version": engine_version,
            "schema_version": evidence_schema,
        })

    generated_at = datetime.now(UTC)
    action = "INSUFFICIENT_DATA" if analysis.get("candle_count", 0) < 30 else "WAIT"
    limitations = [
        "No historical derivatives series is present in this snapshot",
        "This adapter does not emit trade actions",
    ]
    if action == "INSUFFICIENT_DATA":
        limitations.append("At least 30 candles are required for the ChartAnalyzer shared-snapshot context")
    run_id = hashlib.sha256(
        f"{engine_id}:{snapshot.snapshot_id}:{engine_version}:run".encode()
    ).hexdigest()
    proposal_id = hashlib.sha256(
        f"{engine_id}:{snapshot.snapshot_id}:{engine_version}:proposal".encode()
    ).hexdigest()
    return {
        "schema_version": "apex.engine-submission.v1",
        "adapter_schema_version": "1.1",
        "snapshot_id": snapshot.snapshot_id,
        "snapshot_content_hash": snapshot.snapshot_content_hash,
        "execution_mode": "READ_ONLY_RESEARCH",
        "execution_authorized": False,
        "order_routes_available": False,
        "proposal": {
            "proposal_id": proposal_id,
            "engine_id": engine_id,
            "engine_version": engine_version,
            "run_id": run_id,
            "input_snapshot_id": snapshot.snapshot_id,
            "symbol": snapshot.symbol,
            "domain": snapshot.domain,
            "timeframe": snapshot.timeframe,
            "action": action,
            "confidence": 0.0,
            "as_of": snapshot.as_of.isoformat(),
            "generated_at": generated_at.isoformat(),
            "evidence": evidence,
            "rationale": (
                "Descriptive chart context only; no directional strategy policy "
                "is enabled in this adapter."
            ),
            "limitations": limitations,
        },
        "evidence_provenance": provenance,
    }
