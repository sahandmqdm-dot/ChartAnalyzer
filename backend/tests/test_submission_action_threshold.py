from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.integration.apex_snapshot import build_engine_submission


@pytest.mark.parametrize(
    ("candle_count", "expected_action"),
    [(29, "INSUFFICIENT_DATA"), (30, "WAIT")],
)
def test_submission_action_respects_minimum_candle_threshold(candle_count, expected_action):
    now = datetime.now(UTC)
    candles = [{"close": str(100 + index)} for index in range(candle_count)]
    evidence = [
        {
            "evidence_id": f"candle-{index}",
            "key": f"candles[{index}]",
            "source": "bybit",
            "observed_at": now.isoformat(),
            "available_at": now.isoformat(),
            "received_at": now.isoformat(),
            "source_event_id": f"bybit-row-{index}",
            "origin": "LIVE_RESPONSE",
        }
        for index in range(candle_count)
    ]
    snapshot = SimpleNamespace(
        snapshot_id="snapshot-test",
        snapshot_content_hash="content-hash-test",
        symbol="BTCUSDT",
        domain="CRYPTO_FUTURES",
        timeframe="1m",
        as_of=now,
        payload={
            "candles": candles,
            "_source_manifest": {"evidence": evidence},
        },
    )

    submission = build_engine_submission(snapshot, {"candle_count": candle_count})

    assert submission["proposal"]["action"] == expected_action
    assert submission["adapter_schema_version"] == "1.1"
    assert submission["execution_authorized"] is False
    assert submission["order_routes_available"] is False
