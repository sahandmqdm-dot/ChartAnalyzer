from app.market_data.atlas_gateway import AtlasGatewaySpotAdapter
from app.market_data.bybit import BybitSpotAdapter
from app.market_data.nobitex import NobitexSpotAdapter
from app.market_data.provider import MarketDataProvider
from app.settings import settings


def get_market_data_provider() -> MarketDataProvider:
    """Construct the configured public spot market-data provider."""
    providers: dict[str, type[MarketDataProvider]] = {
        "nobitex_spot": NobitexSpotAdapter,
        "bybit_spot": BybitSpotAdapter,
        "atlas_gateway_spot": AtlasGatewaySpotAdapter,
    }
    provider_type = providers.get(settings.market_data_provider.strip().lower())
    if provider_type is None:
        raise RuntimeError("Unsupported MARKET_DATA_PROVIDER configuration")
    return provider_type()
