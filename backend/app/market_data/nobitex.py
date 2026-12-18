from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.market_data.candle import Candle
from app.market_data.provider import MarketDataProviderError
from app.market_data.quality import validate_candle_series
from app.market_data.symbol import Symbol
from app.market_data.timeframe import Timeframe

NOBITEX_HISTORY_URL = "https://apiv2.nobitex.ir/market/udf/history"

NOBITEX_INTERVALS: dict[Timeframe, str] = {
    Timeframe.M1: "1",
    Timeframe.M5: "5",
    Timeframe.M15: "15",
    Timeframe.M30: "30",
    Timeframe.H1: "60",
    Timeframe.H4: "240",
    Timeframe.H6: "360",
    Timeframe.H12: "720",
    Timeframe.D1: "D",
    Timeframe.D3: "3D",
}

NOBITEX_MAX_PAGE_SIZE = 500
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def _close_time(open_time: datetime, timeframe: Timeframe) -> datetime:
    seconds = timeframe.seconds
    if seconds is None:
        raise ValueError("unsupported calendar interval for Nobitex Spot")
    return open_time + timedelta(seconds=seconds, milliseconds=-1)


class NobitexSpotAdapter:
    """Public Nobitex UDF Spot OHLCV adapter."""

    name = "nobitex_spot"

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        timeout: float = 10.0,
        max_retries: int = 2,
        retry_base_delay: float = 0.25,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if retry_base_delay < 0:
            raise ValueError("retry_base_delay must be >= 0")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")

        self._client = client
        self._timeout = timeout
        self._max_retries = max_retries
        self._retry_base_delay = retry_base_delay
        self._sleep = sleep
        self._clock = clock

    async def _get(
        self,
        client: httpx.AsyncClient,
        params: dict[str, Any],
    ) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            try:
                response = await client.get(NOBITEX_HISTORY_URL, params=params)
            except httpx.TransportError:
                if attempt >= self._max_retries:
                    raise
                delay = min(self._retry_base_delay * (2**attempt), 5.0)
                await self._sleep(delay)
                continue

            if (
                response.status_code not in RETRYABLE_STATUS_CODES
                or attempt >= self._max_retries
            ):
                return response

            retry_after = response.headers.get("Retry-After")
            try:
                delay = (
                    min(max(float(retry_after), 0.0), 30.0)
                    if retry_after
                    else min(self._retry_base_delay * (2**attempt), 5.0)
                )
            except ValueError:
                delay = min(self._retry_base_delay * (2**attempt), 5.0)

            await self._sleep(delay)

        raise RuntimeError("unreachable retry state")

    @staticmethod
    def _validate_datetime(value: datetime, field_name: str) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{field_name} must be timezone-aware")
        return value.astimezone(UTC)

    @staticmethod
    def _resolve_interval(interval: str) -> tuple[Timeframe, str]:
        try:
            timeframe = Timeframe(interval)
            provider_interval = NOBITEX_INTERVALS[timeframe]
        except (ValueError, KeyError) as exc:
            raise ValueError(
                f"Nobitex Spot does not support the {interval!r} interval"
            ) from exc

        return timeframe, provider_interval

    async def _fetch_page(
        self,
        symbol: str,
        timeframe: Timeframe,
        provider_interval: str,
        *,
        start_time: datetime,
        end_time: datetime,
        page: int,
    ) -> list[Candle]:
        params = {
            "symbol": symbol,
            "resolution": provider_interval,
            "from": int(start_time.timestamp()),
            "to": int(end_time.timestamp()),
            "page": page,
        }

        client = self._client
        own_client = client is None

        if own_client:
            client = httpx.AsyncClient(timeout=self._timeout)

        try:
            response = await self._get(client, params)
            response.raise_for_status()

            try:
                payload = response.json()
            except ValueError as exc:
                raise MarketDataProviderError(
                    "Nobitex returned invalid JSON"
                ) from exc

        except httpx.HTTPError as exc:
            raise MarketDataProviderError(
                "Nobitex market-data HTTP request failed"
            ) from exc
        finally:
            if own_client and client is not None:
                await client.aclose()

        if not isinstance(payload, dict):
            raise MarketDataProviderError(
                "Nobitex returned an unexpected response"
            )

        status = payload.get("s")

        if status == "no_data":
            return []

        if status != "ok":
            message = payload.get("errmsg", "unsuccessful API response")
            raise MarketDataProviderError(
                f"Nobitex market-data request failed: {message}"
            )

        fields = ("t", "o", "h", "l", "c", "v")
        arrays = {field: payload.get(field) for field in fields}

        if any(not isinstance(value, list) for value in arrays.values()):
            raise MarketDataProviderError(
                "Nobitex returned incomplete candle arrays"
            )

        lengths = {len(value) for value in arrays.values()}

        if len(lengths) != 1:
            raise MarketDataProviderError(
                "Nobitex returned mismatched candle array lengths"
            )

        candles: list[Candle] = []

        try:
            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("adapter clock must be timezone-aware")
            now = now.astimezone(UTC)

            for timestamp, open_price, high, low, close, volume in zip(
                arrays["t"],
                arrays["o"],
                arrays["h"],
                arrays["l"],
                arrays["c"],
                arrays["v"],
                strict=True,
            ):
                open_time = datetime.fromtimestamp(int(timestamp), tz=UTC)
                close_time = _close_time(open_time, timeframe)

                candles.append(
                    Candle(
                        timestamp=open_time,
                        close_time=close_time,
                        is_closed=close_time < now,
                        open=Decimal(str(open_price)),
                        high=Decimal(str(high)),
                        low=Decimal(str(low)),
                        close=Decimal(str(close)),
                        volume=Decimal(str(volume)),
                    )
                )

            candles.sort(key=lambda candle: candle.timestamp)
            return (
                validate_candle_series(candles)
                if candles
                else []
            )

        except (
            ValueError,
            TypeError,
            ArithmeticError,
            InvalidOperation,
            OverflowError,
        ) as exc:
            raise MarketDataProviderError(
                "Nobitex returned invalid candle data"
            ) from exc

    async def fetch_ohlcv(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        limit: int = 500,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> list[Candle]:
        normalized_symbol = str(Symbol(symbol))
        timeframe, provider_interval = self._resolve_interval(interval)

        if not 1 <= limit <= NOBITEX_MAX_PAGE_SIZE:
            raise ValueError(
                f"limit must be between 1 and {NOBITEX_MAX_PAGE_SIZE}"
            )

        now = self._validate_datetime(self._clock(), "adapter clock")

        range_start = (
            self._validate_datetime(start_time, "start_time")
            if start_time is not None
            else datetime(1970, 1, 1, tzinfo=UTC)
        )
        range_end = (
            self._validate_datetime(end_time, "end_time")
            if end_time is not None
            else now
        )

        if range_start > range_end:
            raise ValueError("start_time must be <= end_time")

        candles = await self._fetch_page(
            normalized_symbol,
            timeframe,
            provider_interval,
            start_time=range_start,
            end_time=range_end,
            page=1,
        )

        candles = [
            candle
            for candle in candles
            if range_start <= candle.timestamp <= range_end
        ]

        return candles[-limit:]

    async def fetch_historical_ohlcv(
        self,
        symbol: str,
        interval: str = "1h",
        *,
        start_time: datetime,
        end_time: datetime,
        page_limit: int = 1000,
        max_candles: int = 10_000,
    ) -> list[Candle]:
        normalized_symbol = str(Symbol(symbol))
        timeframe, provider_interval = self._resolve_interval(interval)

        range_start = self._validate_datetime(start_time, "start_time")
        range_end = self._validate_datetime(end_time, "end_time")

        if range_start > range_end:
            raise ValueError("start_time must be <= end_time")
        if not 1 <= page_limit <= 1000:
            raise ValueError("page_limit must be between 1 and 1000")
        if max_candles < 1:
            raise ValueError("max_candles must be >= 1")

        collected: dict[datetime, Candle] = {}
        previous_oldest: datetime | None = None
        page_number = 1

        while page_number <= page_limit and len(collected) < max_candles:
            page = await self._fetch_page(
                normalized_symbol,
                timeframe,
                provider_interval,
                start_time=range_start,
                end_time=range_end,
                page=page_number,
            )

            if not page:
                break

            oldest = min(candle.timestamp for candle in page)

            if previous_oldest is not None and oldest >= previous_oldest:
                raise MarketDataProviderError(
                    "Nobitex historical pagination made no backward progress"
                )

            previous_oldest = oldest

            for candle in page:
                if (
                    range_start <= candle.timestamp <= range_end
                    and candle.timestamp not in collected
                ):
                    collected[candle.timestamp] = candle

            if oldest <= range_start:
                break


            if len(collected) >= max_candles:
                break

            page_number += 1

        result = sorted(
            collected.values(),
            key=lambda candle: candle.timestamp,
        )

        if len(result) > max_candles:
            result = result[-max_candles:]

        return validate_candle_series(result) if result else []
