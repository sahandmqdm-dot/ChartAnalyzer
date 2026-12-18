from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app

client = TestClient(app)


def test_health_endpoint_is_liveness_only():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "chartanalyzer-next"}


def test_readiness_reports_limited_mode_without_optional_database(monkeypatch):
    monkeypatch.setattr(main_module, "database_enabled", lambda: False)
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready_with_limitations"
    assert response.json()["database"] == "disabled"
    assert response.json()["capabilities"]["liquidation_persistence"] == "DISABLED"
    assert response.json()["capabilities"]["liquidation_events"] == "BOUNDED_IN_MEMORY"


def test_readiness_rejects_unavailable_database(monkeypatch):
    async def unavailable():
        return False

    monkeypatch.setattr(main_module, "database_enabled", lambda: True)
    monkeypatch.setattr(main_module, "check_database_connection", unavailable)
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json()["detail"]["database"] == "unavailable"


def test_readiness_accepts_database_round_trip(monkeypatch):
    async def available():
        return True

    monkeypatch.setattr(main_module, "database_enabled", lambda: True)
    monkeypatch.setattr(main_module, "check_database_connection", available)
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json()["database"] == "connected"
