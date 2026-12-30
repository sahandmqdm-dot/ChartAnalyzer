import pytest
from fastapi.testclient import TestClient

from app.auth import _session_token
from app.main import app
from app.settings import settings


@pytest.mark.parametrize("path", [
    "/api/v1/derivatives/overview",
    "/api/v1/derivatives/analysis",
    "/api/v1/derivatives/history",
    "/api/v1/derivatives/risk-tiers",
    "/api/v1/derivatives/mark-price-history",
    "/api/v1/derivatives/market-structure",
    "/api/v1/derivatives/liquidations",
    "/api/v1/derivatives/liquidations/heatmap",
    "/api/v1/derivatives/liquidations/clusters",
])
def test_derivatives_routes_reject_out_of_scope_symbols(monkeypatch, path):
    monkeypatch.setattr(settings, "admin_username", "admin")
    client = TestClient(app)
    client.cookies.set("ca_session", _session_token("admin"))
    response = client.get(path, params={"symbol": "DOGEUSDT"})
    assert response.status_code == 422, (path, response.text)
    assert "outside the active Atlas universe" in response.json()["detail"]


def test_futures_scope_normalizes_case_and_whitespace():
    from app.market_data.futures_scope import normalize_futures_symbol
    assert normalize_futures_symbol(" btcusdt ") == "BTCUSDT"
    assert normalize_futures_symbol("zecusdt") == "ZECUSDT"


def test_futures_scope_rejects_non_usdt_and_unlisted_symbols():
    from app.market_data.futures_scope import normalize_futures_symbol
    with pytest.raises(ValueError, match="USDT perpetual"):
        normalize_futures_symbol("BTCIRT")
    with pytest.raises(ValueError, match="outside the active Atlas universe"):
        normalize_futures_symbol("DOGEUSDT")
