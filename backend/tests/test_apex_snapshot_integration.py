import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.integration import routes
from app.integration.apex_snapshot import (
    SnapshotContractError,
    analyze_verified_snapshot,
    verify_apex_snapshot,
)
from app.main import app


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _envelope(*, provider="bybit", received_offset_ms=-500, alter_input_clock=False):
    now = datetime.now(UTC)
    as_of = now - timedelta(seconds=3)
    created_at = now
    observed = as_of - timedelta(seconds=2)
    available = as_of - timedelta(seconds=1)
    received = as_of + timedelta(milliseconds=received_offset_ms)
    candles = [
        {
            "timestamp": (as_of - timedelta(minutes=2 - index)).isoformat(),
            "symbol": "BTCUSDT",
            "timeframe": "1m",
            "source": provider,
            "open": str(100 + index),
            "high": str(102 + index),
            "low": str(99 + index),
            "close": str(101 + index),
            "volume": "10",
        }
        for index in range(2)
    ]
    payload = {
        "mark_price": "102.1",
        "index_price": "102.0",
        "funding_rate": "0.0001",
        "open_interest": "5000",
        "candles": candles,
        "risk_tiers": [],
    }
    keys = ("mark_price", "index_price", "funding_rate", "open_interest", "candles[0]", "candles[1]")
    evidence = []
    inputs = []
    for index, key in enumerate(keys):
        item_observed = observed
        if alter_input_clock and index == 0:
            item_observed = observed - timedelta(milliseconds=100)
        evidence.append({
            "evidence_id": f"ev-{index}",
            "key": key,
            "source": provider,
            "observed_at": item_observed.isoformat(),
            "available_at": available.isoformat(),
            "received_at": received.isoformat(),
            "timestamp_precision": "ms",
            "source_event_id": f"{provider}:event:{index}",
            "raw_payload_hash": f"{index + 1:064x}",
            "origin": "LIVE_RESPONSE",
        })
        base_key = key.split("[", 1)[0]
        inputs.append({
            "input_id": f"ev-{index}",
            "key": base_key,
            "source": provider,
            "observed_at": observed.isoformat(),
            "available_at": available.isoformat(),
        })

    scope = {
        "provider": provider,
        "symbol": "BTCUSDT",
        "contract_id": "BTCUSDT",
        "domain": "CRYPTO_FUTURES",
        "timeframe": "1m",
        "as_of": as_of.isoformat(),
    }
    atlas_document = {
        "schema_version": "atlas.evidence.v2",
        "scope": scope,
        "payload": payload,
        "evidence": evidence,
    }
    source_hash = hashlib.sha256(_canonical(atlas_document).encode()).hexdigest()
    shared_payload = {
        **payload,
        "_source_manifest": {
            "source_schema": "atlas.evidence.v2",
            "source_content_hash": source_hash,
            "scope": scope,
            "evidence": evidence,
        },
    }
    schema_version = "apex.shared-market.v1"
    identity = {
        "schema_version": schema_version,
        "symbol": "BTCUSDT",
        "domain": "CRYPTO_FUTURES",
        "timeframe": "1m",
        "as_of": as_of.isoformat(),
        "created_at": created_at.isoformat(),
        "payload": shared_payload,
        "inputs": inputs,
    }
    payload_json = _canonical(shared_payload)
    snapshot_id = hashlib.sha256(_canonical(identity).encode()).hexdigest()
    return {
        "snapshot_id": snapshot_id,
        "symbol": "BTCUSDT",
        "domain": "CRYPTO_FUTURES",
        "timeframe": "1m",
        "as_of": as_of.isoformat(),
        "created_at": created_at.isoformat(),
        "payload_json": payload_json,
        "inputs": inputs,
        "schema_version": schema_version,
    }


def test_chartanalyzer_verifies_exact_apex_snapshot_and_analyzes_only_its_payload():
    verified = verify_apex_snapshot(_envelope())
    result = analyze_verified_snapshot(verified)
    assert result["snapshot_id"] == verified.snapshot_id
    assert result["snapshot_content_hash"] == verified.snapshot_content_hash
    assert result["candle_count"] == 2
    assert result["price_change_pct"] is not None
    assert result["provider"] == "bybit"
    assert result["trade_action"] is None
    assert result["execution_mode"] == "READ_ONLY_RESEARCH"
    assert result["execution_authorized"] is False
    assert result["order_routes_available"] is False
    assert result["derivatives_history_status"] == "insufficient_history_single_snapshot_only"


def test_tampered_payload_is_rejected_by_apex_identity_hash():
    envelope = _envelope()
    payload = json.loads(envelope["payload_json"])
    payload["mark_price"] = "999"
    envelope["payload_json"] = _canonical(payload)
    with pytest.raises(SnapshotContractError, match="identity hash mismatch"):
        verify_apex_snapshot(envelope)


def test_provider_receipt_after_cutoff_is_rejected():
    with pytest.raises(SnapshotContractError, match="after as_of"):
        verify_apex_snapshot(_envelope(received_offset_ms=100))


def test_source_evidence_clock_must_match_apex_input_clock():
    with pytest.raises(SnapshotContractError, match="clocks differ"):
        verify_apex_snapshot(_envelope(alter_input_clock=True))


def test_binance_source_is_rejected_by_project_policy():
    with pytest.raises(SnapshotContractError, match="Binance provider is prohibited"):
        verify_apex_snapshot(_envelope(provider="binance_usdm_futures"))


def test_integration_endpoint_uses_supplied_snapshot_without_provider_fetch(monkeypatch):
    monkeypatch.setattr(routes, "market_data_access", lambda request: "atlas_readonly")
    client = TestClient(app)
    response = client.post("/api/v1/integration/apex-snapshot/analyze", json=_envelope())
    assert response.status_code == 200
    body = response.json()
    assert body["trade_action"] is None
    assert body["candle_count"] == 2
    submission = body["submission"]
    assert submission["schema_version"] == "apex.engine-submission.v1"
    assert submission["snapshot_id"] == body["snapshot_id"]
    assert submission["snapshot_content_hash"] == body["snapshot_content_hash"]
    assert submission["execution_mode"] == "READ_ONLY_RESEARCH"
    assert submission["execution_authorized"] is False
    assert submission["order_routes_available"] is False
    assert submission["proposal"]["action"] == "INSUFFICIENT_DATA"
    assert len(submission["proposal"]["evidence"]) == len(submission["evidence_provenance"])
    assert all(
        item["received_at"] <= submission["proposal"]["as_of"]
        for item in submission["evidence_provenance"]
    )
    assert all(
        {"observed_at", "available_at", "received_at"}.issubset(item)
        for item in submission["evidence_provenance"]
    )
    assert all(
        item["origin"] == "LIVE_RESPONSE"
        and item["provenance_verified"] is True
        and item["source_row_key"]
        for item in submission["proposal"]["evidence"]
    )
    assert all(
        item["engine_id"] == "chartanalyzer"
        and item["engine_version"] == submission["proposal"]["engine_version"]
        for item in submission["evidence_provenance"]
    )


def test_integration_endpoint_rejects_invalid_snapshot(monkeypatch):
    monkeypatch.setattr(routes, "market_data_access", lambda request: "atlas_readonly")
    client = TestClient(app)
    envelope = _envelope()
    envelope["snapshot_id"] = "0" * 64
    response = client.post("/api/v1/integration/apex-snapshot/analyze", json=envelope)
    assert response.status_code == 422

def _rehash_envelope(envelope):
    payload = json.loads(envelope["payload_json"])
    manifest = payload["_source_manifest"]
    atlas_document = {
        "schema_version": "atlas.evidence.v2",
        "scope": manifest["scope"],
        "payload": {key: value for key, value in payload.items() if key != "_source_manifest"},
        "evidence": manifest["evidence"],
    }
    manifest["source_content_hash"] = hashlib.sha256(
        _canonical(atlas_document).encode()
    ).hexdigest()
    envelope["payload_json"] = _canonical(payload)
    identity = {
        "schema_version": envelope["schema_version"],
        "symbol": envelope["symbol"],
        "domain": envelope["domain"],
        "timeframe": envelope["timeframe"],
        "as_of": envelope["as_of"],
        "created_at": envelope["created_at"],
        "payload": payload,
        "inputs": [
            {
                "input_id": item["input_id"],
                "key": item["key"],
                "source": item["source"],
                "observed_at": datetime.fromisoformat(item["observed_at"]).isoformat(),
                "available_at": datetime.fromisoformat(item["available_at"]).isoformat(),
            }
            for item in envelope["inputs"]
        ],
    }
    envelope["snapshot_id"] = hashlib.sha256(_canonical(identity).encode()).hexdigest()
    return envelope


def _add_order_book_evidence(envelope, *, matching_engine_offset_seconds=-2):
    payload = json.loads(envelope["payload_json"])
    manifest = payload["_source_manifest"]
    as_of = datetime.fromisoformat(envelope["as_of"])
    observed = as_of - timedelta(seconds=3)
    available = as_of - timedelta(seconds=2)
    received = as_of - timedelta(seconds=1)
    payload["order_book"] = {
        "best_bid": "100",
        "best_ask": "101",
        "best_bid_size": "2",
        "best_ask_size": "3",
        "spread": "1",
        "spread_bps": "99.5024875621890547263681592",
        "matching_engine_timestamp": (
            as_of + timedelta(seconds=matching_engine_offset_seconds)
        ).isoformat(),
    }
    manifest["evidence"].append({
        "evidence_id": "ev-order-book",
        "key": "order_book",
        "source": manifest["scope"]["provider"],
        "observed_at": observed.isoformat(),
        "available_at": available.isoformat(),
        "received_at": received.isoformat(),
        "timestamp_precision": "ms",
        "source_event_id": "order-book:event:1",
        "raw_payload_hash": "f" * 64,
        "origin": "LIVE_RESPONSE",
    })
    envelope["inputs"].append({
        "input_id": "ev-order-book",
        "key": "order_book",
        "source": manifest["scope"]["provider"],
        "observed_at": observed.isoformat(),
        "available_at": available.isoformat(),
    })
    envelope["payload_json"] = _canonical(payload)
    return _rehash_envelope(envelope)


def test_duplicate_source_event_identity_is_rejected_even_with_valid_hashes():
    envelope = _envelope()
    payload = json.loads(envelope["payload_json"])
    evidence = payload["_source_manifest"]["evidence"]
    evidence[1]["source_event_id"] = evidence[0]["source_event_id"]
    envelope["payload_json"] = _canonical(payload)
    _rehash_envelope(envelope)

    with pytest.raises(SnapshotContractError, match="duplicate or malformed source event"):
        verify_apex_snapshot(envelope)


def test_future_matching_engine_timestamp_is_rejected_even_with_valid_hashes():
    envelope = _add_order_book_evidence(
        _envelope(), matching_engine_offset_seconds=30
    )

    with pytest.raises(SnapshotContractError, match="order_book.matching_engine_timestamp is after as_of"):
        verify_apex_snapshot(envelope)


def test_matching_engine_timestamp_after_receipt_is_rejected():
    envelope = _add_order_book_evidence(
        _envelope(), matching_engine_offset_seconds=-0.5
    )

    with pytest.raises(SnapshotContractError, match="order_book.matching_engine_timestamp is after evidence receipt"):
        verify_apex_snapshot(envelope)
