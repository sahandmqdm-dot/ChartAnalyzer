from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth import market_data_access
from app.market_data.cache import AsyncTTLCache
from app.market_data.futures import (
    FuturesMarketDataError,
    FuturesMarketDataProvider,
)
from app.market_data.futures_registry import get_futures_provider
from app.market_data.futures_scope import normalize_futures_symbol

router = APIRouter(prefix="/api/v1/derivatives", tags=["derivatives"])
_overview_cache: AsyncTTLCache = AsyncTTLCache(ttl_seconds=10, max_entries=256)


@router.get("/overview")
async def futures_overview(
    request: Request,
    symbol: str = Query(min_length=2, max_length=30),
    adapter: FuturesMarketDataProvider = Depends(get_futures_provider),  # noqa: B008
):
    """Return public linear-perpetual market context; no trading endpoints are exposed."""
    market_data_access(request)
    try:
        normalized_symbol = normalize_futures_symbol(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    cache_key = f"{adapter.name}|linear_perpetual|{normalized_symbol}"

    async def load_overview():
        try:
            return await adapter.fetch_overview(normalized_symbol)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except FuturesMarketDataError as exc:
            raise HTTPException(
                status_code=502,
                detail="Futures market-data provider unavailable or invalid",
            ) from exc

    result = await _overview_cache.get_or_create(cache_key, load_overview)
    return result.model_dump(mode="json")
