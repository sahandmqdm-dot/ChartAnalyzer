import asyncio

from fastapi import APIRouter, HTTPException, Query, Request

from app.auth import market_data_access
from app.market_data.futures import FuturesMarketDataError
from app.market_data.futures_analysis import analyze_futures_context
from app.market_data.futures_registry import (
    get_futures_history_provider,
    get_mark_price_provider,
)
from app.market_data.futures_scope import normalize_futures_symbol

router = APIRouter(prefix="/api/v1/derivatives", tags=["derivatives"])
_PERIODS = {"5m", "15m", "30m", "1h", "4h", "1d"}


@router.get("/analysis")
async def futures_analysis(
    request: Request,
    symbol: str = Query(min_length=2, max_length=30),
    period: str = Query(default="1h"),
):
    """Return descriptive futures positioning context; never a trade instruction."""
    market_data_access(request)
    try:
        normalized = normalize_futures_symbol(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if period not in _PERIODS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported period. Choose one of: {', '.join(sorted(_PERIODS))}",
        )

    try:
        history_adapter = get_futures_history_provider()
        price_adapter = get_mark_price_provider()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail="Futures analysis providers are not configured",
        ) from exc
    try:
        history, mark_price = await asyncio.gather(
            history_adapter.fetch_history(normalized, period, 200),
            price_adapter.fetch_mark_price_history(normalized, period, 3),
        )
    except FuturesMarketDataError as exc:
        raise HTTPException(
            status_code=502,
            detail="Futures history provider unavailable or returned invalid data",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return analyze_futures_context(history, mark_price.candles).model_dump(mode="json")
