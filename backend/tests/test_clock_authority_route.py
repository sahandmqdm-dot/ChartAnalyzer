import httpx
from fastapi.testclient import TestClient

from app import main


def blocked_payload():
    return {
        "schema": "atlas.clock-authority.status.v1",
        "status": "AVAILABLE",
        "journal_integrity": "VALID",
        "authority_policy_status": "BLOCKED",
        "authority_policy_reasons": ["INDEPENDENT_CLOCK_QUORUM_MISSING"],
        "timestamp_ingestion_allowed": False,
        "observations": [
            {"source_id": "https-timeapi", "protocol": "HTTPS",
             "offset_ms": 4.5, "round_trip_ms": 28.0,
             "uncertainty_ms": 16.0, "independence_verified": False},
        ],
        "offset_drift_ms": None,
        "consensus": {"status": "NO_QUORUM"},
        "pit_certified": False,
        "execution_authorized": False,
        "live_trading_enabled": False,
    }


def test_clock_authority_endpoint_proxies_central_blocked_status(monkeypatch):
    payload = blocked_payload()

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, url, headers):
            assert url == "http://127.0.0.1:8766/api/v1/market-data/clock-authority"
            assert headers["Authorization"] == "Bearer " + "r" * 40
            return httpx.Response(
                200, json=payload,
                request=httpx.Request("GET", url),
            )

    monkeypatch.setattr(main.settings, "atlas_clock_authority_url",
                        "http://127.0.0.1:8766/api/v1/market-data/clock-authority")
    monkeypatch.setattr(main.settings, "atlas_clock_authority_token", "")
    monkeypatch.setattr(main.settings, "atlas_readonly_token", "r" * 40)
    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **_kwargs: FakeClient())

    response = TestClient(main.app).get("/api/v1/system/clock-authority")
    assert response.status_code == 200
    assert response.json()["schema"] == "atlas.clock-authority.status.v1"
    assert response.json()["timestamp_ingestion_allowed"] is False
    assert response.json()["consensus"]["status"] == "NO_QUORUM"
    assert response.json()["observations"][0]["round_trip_ms"] == 28.0
    assert response.json()["execution_authorized"] is False


def test_clock_authority_endpoint_fails_closed_when_atlas_is_unreachable(monkeypatch):
    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, *_args, **_kwargs):
            raise httpx.ConnectError("offline")

    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **_kwargs: FakeClient())
    response = TestClient(main.app).get("/api/v1/system/clock-authority")
    assert response.status_code == 503
    assert response.json()["detail"] == "Central Atlas Clock Authority is unavailable"
