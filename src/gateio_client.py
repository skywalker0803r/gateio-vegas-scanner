"""Rate-limited asynchronous access to Gate.io's public spot API."""

import asyncio
from dataclasses import dataclass
import json
import logging
import math
import time
from typing import Any

import aiohttp

from src.config import (
    API_BASE_URL,
    CANDLE_LIMIT,
    MAX_CONCURRENCY,
    MAX_RETRIES,
    REQUEST_INTERVAL_SECONDS,
)

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = {
    "10s": 10,
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "4h": 14400,
    "8h": 28800,
    "1d": 86400,
    "7d": 604800,
}
EXCLUDED_PAIRS = {
    "USDC_USDT",
    "FDUSD_USDT",
    "DAI_USDT",
    "TUSD_USDT",
    "USDE_USDT",
}
LEVERAGE_MARKERS = ("3L", "3S", "5L", "5S")


class GateIOError(RuntimeError):
    """Raised when Gate.io returns an invalid response or a request fails."""


@dataclass(frozen=True)
class PairTicker:
    currency_pair: str
    quote_volume: float


@dataclass(frozen=True)
class Candle:
    timestamp: int
    quote_volume: float
    close: float
    high: float
    low: float
    open: float
    base_volume: float


def normalize_candles(
    rows: list[list[Any]], interval: str, now_timestamp: float | None = None
) -> list[Candle]:
    """Parse Gate.io candle rows and retain completed, valid candles only."""
    if interval not in INTERVAL_SECONDS:
        raise ValueError(f"Unsupported candle interval: {interval}")
    now = time.time() if now_timestamp is None else now_timestamp
    duration = INTERVAL_SECONDS[interval]
    candles: list[Candle] = []

    for row in rows:
        if len(row) < 7:
            continue
        try:
            timestamp = int(row[0])
            quote_volume, close, high, low, open_price, base_volume = (
                float(value) for value in row[1:7]
            )
        except (TypeError, ValueError, OverflowError):
            continue
        values = (quote_volume, close, high, low, open_price, base_volume)
        if not all(math.isfinite(value) for value in values) or close <= 0:
            continue
        if timestamp < 0:
            continue
        if timestamp + duration > now:
            continue
        if len(row) >= 8 and str(row[7]).lower() not in {"true", "1"}:
            continue
        candles.append(
            Candle(
                timestamp,
                quote_volume,
                close,
                high,
                low,
                open_price,
                base_volume,
            )
        )

    candles.sort(key=lambda candle: candle.timestamp)
    return candles


def _is_excluded_pair(pair: str) -> bool:
    if pair in EXCLUDED_PAIRS:
        return True
    base = pair.removesuffix("_USDT")
    return any(marker in base for marker in LEVERAGE_MARKERS)


class GateIOClient:
    def __init__(
        self,
        min_quote_volume_usdt: float,
        *,
        concurrency: int = MAX_CONCURRENCY,
        request_interval: float = REQUEST_INTERVAL_SECONDS,
        max_retries: int = MAX_RETRIES,
    ) -> None:
        self.min_quote_volume_usdt = min_quote_volume_usdt
        self._semaphore = asyncio.Semaphore(concurrency)
        self._request_interval = request_interval
        self._max_retries = max_retries
        self._rate_lock = asyncio.Lock()
        self._next_request_at = 0.0
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "GateIOClient":
        timeout = aiohttp.ClientTimeout(total=20)
        self._session = aiohttp.ClientSession(
            timeout=timeout,
            headers={"Accept": "application/json", "User-Agent": "vegas-scanner/1.0"},
        )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _pace_request(self) -> None:
        async with self._rate_lock:
            loop = asyncio.get_running_loop()
            delay = self._next_request_at - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_request_at = (
                max(loop.time(), self._next_request_at) + self._request_interval
            )

    async def _get_json(
        self, path: str, params: dict[str, str | int] | None = None
    ) -> Any:
        if self._session is None:
            raise RuntimeError("GateIOClient must be used inside 'async with'.")
        url = f"{API_BASE_URL}{path}"
        last_error: Exception | None = None

        for attempt in range(self._max_retries + 1):
            retry_delay: float | None = None
            try:
                async with self._semaphore:
                    await self._pace_request()
                    async with self._session.get(url, params=params) as response:
                        if response.status == 429 or response.status >= 500:
                            body = (await response.text())[:300]
                            last_error = GateIOError(
                                f"Gate.io HTTP {response.status} for {path}: {body}"
                            )
                            retry_after = response.headers.get("Retry-After")
                            retry_delay = (
                                min(float(retry_after), 30.0)
                                if retry_after and retry_after.replace(".", "", 1).isdigit()
                                else min(0.5 * (2**attempt), 8.0)
                            )
                        elif response.status >= 400:
                            body = (await response.text())[:300]
                            raise GateIOError(
                                f"Gate.io HTTP {response.status} for {path}: {body}"
                            )
                        else:
                            try:
                                return await response.json(content_type=None)
                            except (aiohttp.ContentTypeError, json.JSONDecodeError) as exc:
                                raise GateIOError(
                                    f"Gate.io returned invalid JSON for {path}."
                                ) from exc
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_error = exc
                retry_delay = min(0.5 * (2**attempt), 8.0)

            if retry_delay is None:
                break
            if attempt >= self._max_retries:
                break
            logger.warning(
                "Retrying Gate.io request path=%s attempt=%d/%d delay=%.1fs",
                path,
                attempt + 1,
                self._max_retries,
                retry_delay,
            )
            await asyncio.sleep(retry_delay)

        raise GateIOError(f"Gate.io request failed for {path}.") from last_error

    async def get_usdt_pairs(self) -> list[PairTicker]:
        payload = await self._get_json("/spot/tickers")
        if not isinstance(payload, list):
            raise GateIOError("Gate.io tickers response was not a list.")

        pairs: list[PairTicker] = []
        for ticker in payload:
            if not isinstance(ticker, dict):
                continue
            pair = ticker.get("currency_pair")
            if not isinstance(pair, str) or not pair.endswith("_USDT"):
                continue
            if _is_excluded_pair(pair):
                continue
            try:
                quote_volume = float(ticker.get("quote_volume", "nan"))
            except (TypeError, ValueError):
                continue
            if (
                math.isfinite(quote_volume)
                and quote_volume >= self.min_quote_volume_usdt
            ):
                pairs.append(PairTicker(pair, quote_volume))

        return sorted(pairs, key=lambda item: (-item.quote_volume, item.currency_pair))

    async def get_candlesticks(
        self, pair: str, interval: str = "1h", limit: int = CANDLE_LIMIT
    ) -> list[Candle]:
        if interval not in INTERVAL_SECONDS:
            raise ValueError(f"Unsupported candle interval: {interval}")
        if not 1 <= limit <= CANDLE_LIMIT:
            raise ValueError(f"limit must be between 1 and {CANDLE_LIMIT}.")
        payload = await self._get_json(
            "/spot/candlesticks",
            {"currency_pair": pair, "interval": interval, "limit": limit},
        )
        if not isinstance(payload, list):
            raise GateIOError(f"Gate.io candles response was not a list for {pair}.")
        candles = normalize_candles(payload, interval)
        if not candles:
            logger.info("No completed candles returned for %s", pair)
        return candles
