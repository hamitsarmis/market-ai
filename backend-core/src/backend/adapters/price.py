"""Price adapter. The confirmation engine pulls a recent kline window per instrument.

v1 uses Binance public **REST** klines (reusing ``intelligence.datafeeds.binance``),
so the live confirmation runs the EXACT same ``simulate_confirmation`` code path as
the backtest — only the data source differs. A websocket kline/trade stream is the
latency optimization to add behind this same interface later.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

from intelligence.datafeeds.binance import DEFAULT_BASE_URL, INTERVAL_MS, fetch_klines
from intelligence.prices import PriceSeries


class PriceFeed(ABC):
    """Source of recent price for an instrument."""

    @abstractmethod
    async def recent_series(
        self, instrument: str, lookback_seconds: int, *, interval: Optional[str] = None
    ) -> PriceSeries: ...

    async def series_between(
        self, instrument: str, start: datetime, end: datetime, *, interval: Optional[str] = None
    ) -> PriceSeries:
        """Historical window [start, end] — needed to resolve a confirmation whose
        deadline already passed (e.g. after a restart killed the live watcher).
        Not abstract so existing fakes/adapters keep working."""
        raise NotImplementedError(f"{type(self).__name__} cannot fetch historical windows")

    async def price_now(self, instrument: str) -> Optional[float]:
        series = await self.recent_series(instrument, 180)
        return series.price_at(datetime.now(timezone.utc))


class BinancePriceFeed(PriceFeed):
    def __init__(self, base_url: str = DEFAULT_BASE_URL, interval: str = "1m") -> None:
        self.base_url = base_url
        self.interval = interval

    async def recent_series(
        self, instrument: str, lookback_seconds: int, *, interval: Optional[str] = None
    ) -> PriceSeries:
        interval = interval or self.interval
        interval_s = INTERVAL_MS[interval] // 1000
        end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        start_ms = end_ms - (lookback_seconds + interval_s) * 1000
        # fetch_klines is sync (httpx) — run it off the event loop.
        rows = await asyncio.to_thread(
            fetch_klines, instrument, interval, start_ms, end_ms,
            base_url=self.base_url, pause=0.0,
        )
        frame = pd.DataFrame(
            rows, columns=["instrument", "open_time", "open", "high", "low", "close", "volume"]
        )
        return PriceSeries.from_frame(frame, instrument, interval_s=interval_s)

    async def series_between(
        self, instrument: str, start: datetime, end: datetime, *, interval: Optional[str] = None
    ) -> PriceSeries:
        interval = interval or self.interval
        interval_s = INTERVAL_MS[interval] // 1000
        start_ms = int(start.timestamp() * 1000) - interval_s * 1000
        end_ms = int(end.timestamp() * 1000) + interval_s * 1000
        rows = await asyncio.to_thread(
            fetch_klines, instrument, interval, start_ms, end_ms,
            base_url=self.base_url, pause=0.0,
        )
        frame = pd.DataFrame(
            rows, columns=["instrument", "open_time", "open", "high", "low", "close", "volume"]
        )
        return PriceSeries.from_frame(frame, instrument, interval_s=interval_s)


def make_price_feed(settings) -> PriceFeed:
    return BinancePriceFeed(base_url=settings.binance_base_url)
