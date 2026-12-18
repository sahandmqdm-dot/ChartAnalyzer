import pytest

from app.market_data.atlas_gateway import AtlasGatewaySpotAdapter
from app.market_data.bybit import BybitSpotAdapter
from app.market_data.nobitex import NobitexSpotAdapter
from app.market_data.provider import MarketDataProvider
from app.market_data.registry import get_market_data_provider
from app.settings import settings


def test_nobitex_adapter_matches_provider_contract():
    provider: MarketDataProvider = NobitexSpotAdapter()
    assert provider.name == "nobitex_spot"
    assert callable(provider.fetch_ohlcv)


def test_registry_defaults_to_nobitex_provider(monkeypatch):
    monkeypatch.setattr(settings, "market_data_provider", "nobitex_spot")
    provider = get_market_data_provider()
    assert isinstance(provider, NobitexSpotAdapter)
    assert provider.name == "nobitex_spot"


def test_registry_returns_configured_bybit_provider(monkeypatch):
    monkeypatch.setattr(settings, "market_data_provider", "bybit_spot")
    provider = get_market_data_provider()
    assert isinstance(provider, BybitSpotAdapter)
    assert provider.name == "bybit_spot"


def test_registry_rejects_unknown_provider(monkeypatch):
    monkeypatch.setattr(settings, "market_data_provider", "unknown")
    with pytest.raises(RuntimeError, match="Unsupported"):
        get_market_data_provider()


def test_registry_returns_atlas_gateway_spot_provider(monkeypatch):
    monkeypatch.setattr(settings, "market_data_provider", "atlas_gateway_spot")
    monkeypatch.setattr(settings, "atlas_gateway_token", "t" * 40)
    provider = get_market_data_provider()
    assert isinstance(provider, AtlasGatewaySpotAdapter)
    assert provider.name == "atlas_gateway_spot"
