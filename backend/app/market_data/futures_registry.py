"""Central registry for independently configured futures market-data adapters."""

from app.market_data.futures import (
    BybitLinearFuturesAdapter,
    FuturesMarketDataProvider,
    OKXLinearFuturesAdapter,
)
from app.market_data.futures_history import (
    BybitLinearFuturesHistoryAdapter,
    OKXLinearFuturesHistoryAdapter,
)
from app.market_data.mark_price import (
    BybitLinearMarkPriceAdapter,
    OKXLinearMarkPriceAdapter,
)
from app.settings import settings


def _validate_provider() -> None:
    if settings.futures_market_data_provider not in {"bybit_linear", "okx_linear"}:
        raise RuntimeError("Unsupported FUTURES_MARKET_DATA_PROVIDER configuration")


def get_futures_provider() -> FuturesMarketDataProvider:
    """Construct the configured futures overview provider."""
    if settings.atlas_futures_overview_enabled:
        from app.market_data.atlas_futures import AtlasFuturesEventAdapter

        return AtlasFuturesEventAdapter()
    _validate_provider()
    if settings.futures_market_data_provider == "okx_linear":
        return OKXLinearFuturesAdapter()
    return BybitLinearFuturesAdapter()


def get_futures_history_provider() -> BybitLinearFuturesHistoryAdapter | OKXLinearFuturesHistoryAdapter:
    """Construct the configured futures history provider."""
    _validate_provider()
    if settings.futures_market_data_provider == "okx_linear":
        return OKXLinearFuturesHistoryAdapter()
    return BybitLinearFuturesHistoryAdapter()


def get_mark_price_provider() -> BybitLinearMarkPriceAdapter | OKXLinearMarkPriceAdapter:
    """Construct the configured futures mark-price provider."""
    _validate_provider()
    if settings.futures_market_data_provider == "okx_linear":
        return OKXLinearMarkPriceAdapter()
    return BybitLinearMarkPriceAdapter()
