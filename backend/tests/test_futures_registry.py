from app.market_data.futures import BybitLinearFuturesAdapter, OKXLinearFuturesAdapter
from app.market_data.futures_history import (
    BybitLinearFuturesHistoryAdapter,
    OKXLinearFuturesHistoryAdapter,
)
from app.market_data.futures_registry import (
    get_futures_history_provider,
    get_futures_provider,
    get_mark_price_provider,
)
from app.market_data.mark_price import BybitLinearMarkPriceAdapter, OKXLinearMarkPriceAdapter
from app.settings import settings


def test_futures_provider_is_independent_of_nobitex_spot(monkeypatch):
    monkeypatch.setattr(settings, "market_data_provider", "nobitex_spot")
    monkeypatch.setattr(settings, "futures_market_data_provider", "bybit_linear")

    provider = get_futures_provider()

    assert isinstance(provider, BybitLinearFuturesAdapter)
    assert provider.name == "bybit_linear_futures"


def test_futures_provider_is_independent_of_bybit_spot(monkeypatch):
    monkeypatch.setattr(settings, "market_data_provider", "bybit_spot")
    monkeypatch.setattr(settings, "futures_market_data_provider", "bybit_linear")

    provider = get_futures_provider()

    assert isinstance(provider, BybitLinearFuturesAdapter)
    assert provider.name == "bybit_linear_futures"


def test_futures_history_registry_returns_bybit_adapter(monkeypatch):
    monkeypatch.setattr(settings, "futures_market_data_provider", "bybit_linear")
    provider = get_futures_history_provider()

    assert isinstance(provider, BybitLinearFuturesHistoryAdapter)


def test_mark_price_registry_returns_bybit_adapter(monkeypatch):
    monkeypatch.setattr(settings, "futures_market_data_provider", "bybit_linear")
    provider = get_mark_price_provider()

    assert isinstance(provider, BybitLinearMarkPriceAdapter)


def test_okx_is_selected_for_overview_history_and_mark_price(monkeypatch):
    monkeypatch.setattr(settings, "futures_market_data_provider", "okx_linear")
    monkeypatch.setattr(settings, "atlas_readonly_token", "t" * 40)
    assert isinstance(get_futures_provider(), OKXLinearFuturesAdapter)
    assert isinstance(get_futures_history_provider(), OKXLinearFuturesHistoryAdapter)
    assert isinstance(get_mark_price_provider(), OKXLinearMarkPriceAdapter)



def test_atlas_futures_overview_can_be_enabled_without_changing_history_provider(monkeypatch):
    from app.market_data.atlas_futures import AtlasFuturesEventAdapter

    monkeypatch.setattr(settings, "atlas_futures_overview_enabled", True)
    monkeypatch.setattr(settings, "futures_market_data_provider", "okx_linear")
    monkeypatch.setattr(settings, "atlas_readonly_token", "t" * 40)
    assert isinstance(get_futures_provider(), AtlasFuturesEventAdapter)
    assert isinstance(get_futures_history_provider(), OKXLinearFuturesHistoryAdapter)
    assert isinstance(get_mark_price_provider(), OKXLinearMarkPriceAdapter)
