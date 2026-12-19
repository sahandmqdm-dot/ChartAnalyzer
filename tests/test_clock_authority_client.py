from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

import clock_authority_client as client


def ready_payload():
    return {
        "schema": "atlas.clock-authority.status.v1",
        "status": "AVAILABLE",
        "journal_integrity": "VALID",
        "journal_records_verified": 42,
        "broken_sequence": None,
        "timestamp_ingestion_allowed": True,
        "authority_policy_status": "PASS_FOR_LOCAL_TIMESTAMPING",
        "ingestion_gate": {
            "status": "PASS_FOR_LOCAL_TIMESTAMPING",
            "timestamp_ingestion_allowed": True,
            "reasons": [],
        },
        "authority_policy_reasons": [],
        "last_cycle": {
            "type": "AUTHORITY_CYCLE",
            "recorded_at": datetime.now(UTC).isoformat(),
            "policy": {
                "status": "PASS_FOR_LOCAL_TIMESTAMPING",
                "timestamp_ingestion_allowed": True,
            },
        },
        "consensus": {
            "status": "CONSENSUS",
            "independent_groups": 2,
            "accepted_sources": ["ntp_a", "ntp_b"],
            "uncertainty_ms": 70.0,
        },
        "observations": [
            {"source_id": "ntp_a", "independence_group": "asn_a", "independence_verified": True},
            {"source_id": "ntp_b", "independence_group": "asn_b", "independence_verified": True},
        ],
        "pit_certified": False,
        "pit_gate_passed": False,
        "execution_authorized": False,
        "live_trading_enabled": False,
    }


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.raw = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size):
        return self.raw[:size]


def test_fetch_uses_local_endpoint_and_bearer_token(monkeypatch):
    seen = {}
    class Opener:
        def open(self, request, timeout):
            seen["url"] = request.full_url
            seen["authorization"] = request.get_header("Authorization")
            seen["timeout"] = timeout
            return FakeResponse(ready_payload())
    monkeypatch.setattr(client, "build_opener", lambda *_args: Opener())
    result = client.fetch_clock_authority_status(token="x" * 40)
    assert result["schema"] == "atlas.clock-authority.status.v1"
    assert seen["url"].endswith(client.ENDPOINT_PATH)
    assert seen["authorization"] == "Bearer " + "x" * 40
    assert seen["timeout"] == 2.5


@pytest.mark.parametrize("url", [
    "http://192.168.1.5/api/v1/market-data/clock-authority",
    "https://127.0.0.1/api/v1/market-data/clock-authority",
    "http://127.0.0.1/other",
    "http://user:pass@127.0.0.1/api/v1/market-data/clock-authority",
])
def test_fetch_rejects_non_loopback_or_ambiguous_urls(url):
    with pytest.raises(client.ClockAuthorityUnavailable, match="URL_INVALID"):
        client.fetch_clock_authority_status(url=url)


def test_gate_accepts_only_fresh_independent_clock_quorum():
    payload = ready_payload()
    assert client.require_clock_authority_ready(status=payload) == payload


def test_gate_blocks_unhealthy_clock_even_when_journal_is_valid():
    payload = ready_payload()
    payload["authority_policy_status"] = "BLOCKED"
    payload["timestamp_ingestion_allowed"] = False
    payload["authority_policy_reasons"] = ["CLOCK_OFFSET_OUT_OF_TOLERANCE"]
    payload["last_cycle"]["policy"]["status"] = "BLOCKED"
    payload["last_cycle"]["policy"]["timestamp_ingestion_allowed"] = False
    with pytest.raises(client.ClockAuthorityUnavailable, match="CLOCK_AUTHORITY_BLOCKED"):
        client.require_clock_authority_ready(status=payload)


def test_gate_requires_three_cycle_stability_from_atlas_ingestion_gate():
    payload = ready_payload()
    payload["ingestion_gate"] = {
        "status": "BLOCKED",
        "timestamp_ingestion_allowed": False,
        "reasons": ["CLOCK_AUTHORITY_STABILITY_QUORUM_PENDING"],
    }
    with pytest.raises(client.ClockAuthorityUnavailable, match="STABILITY_GATE_BLOCKED"):
        client.require_clock_authority_ready(status=payload)


def test_gate_rejects_stale_cycle_and_correlated_sources():
    payload = ready_payload()
    payload["last_cycle"]["recorded_at"] = (
        datetime.now(UTC) - timedelta(seconds=181)
    ).isoformat()
    with pytest.raises(client.ClockAuthorityUnavailable, match="CYCLE_STALE"):
        client.require_clock_authority_ready(status=payload)

    payload = ready_payload()
    payload["observations"][1]["independence_group"] = "asn_a"
    with pytest.raises(client.ClockAuthorityUnavailable, match="INDEPENDENCE_EVIDENCE_INSUFFICIENT"):
        client.require_clock_authority_ready(status=payload)


def test_gate_never_accepts_pit_or_execution_authorization():
    payload = ready_payload()
    payload["execution_authorized"] = True
    with pytest.raises(client.ClockAuthorityUnavailable, match="SAFETY_CONTRACT_INVALID"):
        client.require_clock_authority_ready(status=payload)


def test_dashboard_surfaces_stability_gate_reasons(monkeypatch):
    payload = ready_payload()
    payload["ingestion_gate"] = {
        "status": "BLOCKED",
        "timestamp_ingestion_allowed": False,
        "reasons": ["CLOCK_AUTHORITY_STABILITY_QUORUM_PENDING"],
    }
    monkeypatch.setattr(client, "fetch_clock_authority_status", lambda: payload)
    result = client.dashboard_clock_status()
    assert result["state"] == "UNTRUSTED_TIME"
    assert result["ingestion_gate_status"] == "BLOCKED"
    assert result["timestamp_ingestion_allowed"] is False
    assert any("STABILITY_QUORUM_PENDING" in item for item in result["reasons"])


def test_raw_candle_collection_remains_available_but_untrusted(monkeypatch):
    import numpy as np
    import pandas as pd
    import app

    n = 60
    close = np.full(n, 100.0)
    frame = pd.DataFrame({
        "time": np.arange(n) * 3600.0,
        "open": close,
        "high": close + 1,
        "low": close - 1,
        "close": close,
        "volume": np.ones(n),
    })
    monkeypatch.setattr(app, "load_cached", lambda *args, **kwargs: frame.copy())
    monkeypatch.setattr(app, "dashboard_clock_status", lambda: {
        "state": "UNTRUSTED_TIME",
        "timestamp_ingestion_allowed": False,
        "reasons": ["CLOCK_OFFSET_OUT_OF_TOLERANCE"],
    })

    result = app.api_raw_candles(source="ramzinex", symbol="BTCIRT", tf="1h", n=60)
    assert result["raw_only"] is True
    assert result["read_only"] is True
    assert len(result["candles"]) == 60
    assert result["timestamp_trust"] == "UNTRUSTED_TIME"
    assert result["analysis_allowed"] is False
    assert result["pit_certified"] is False
    assert result["execution_authorized"] is False


def test_chartanalyzer_marks_research_routes_as_clock_gated():
    import app
    assert app.app.routes[("GET", "/api/analyze")]._requires_clock_authority is True
    assert app.app.routes[("GET", "/api/forecast")]._requires_clock_authority is True
    assert app.app.routes[("POST", "/api/research-lab/holdout/evaluate")]._requires_clock_authority is True
    assert app.app.routes[("GET", "/api/iran-crypto/candles")]._requires_clock_authority is False
    assert app.app.routes[("GET", "/api/clock-authority")]._requires_clock_authority is False
