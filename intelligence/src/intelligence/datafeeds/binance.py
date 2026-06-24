"""Binance public REST klines → the backtest's canonical price CSV.

Endpoint: ``GET {base}/api/v3/klines`` (free, no auth). Row format is the standard
12-element array; we keep ``open_time, open, high, low, close, volume`` plus an
``instrument`` column so several symbols share one CSV (``PriceStore.from_csv``).
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import pandas as pd

from .http import JsonGetter, http_get_json

logger = logging.getLogger("intelligence.datafeeds.binance")

DEFAULT_BASE_URL = "https://api.binance.com"

INTERVAL_MS = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "6h": 21_600_000,
    "12h": 43_200_000,
    "1d": 86_400_000,
}

PRICE_COLUMNS = ["instrument", "open_time", "open", "high", "low", "close", "volume"]


def to_ms(value) -> int:
    """Coerce a date string / datetime / epoch (s or ms) to epoch milliseconds (UTC)."""
    if isinstance(value, (int, float)):
        v = int(value)
        return v if v > 10**12 else v * 1000
    ts = pd.Timestamp(value)
    if ts.tz is None:
        ts = ts.tz_localize("UTC")
    return int(ts.value // 1_000_000)


def klines_to_rows(symbol: str, raw: list) -> list[dict]:
    """Map raw Binance kline arrays to canonical price rows."""
    return [
        {
            "instrument": symbol,
            "open_time": int(k[0]),
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
            "volume": float(k[5]),
        }
        for k in raw
    ]


def fetch_klines(
    symbol: str,
    interval: str,
    start,
    end,
    *,
    base_url: str = DEFAULT_BASE_URL,
    get_json: JsonGetter = http_get_json,
    page_limit: int = 1000,
    pause: float = 0.2,
) -> list[dict]:
    """Fetch klines for one symbol over [start, end], paginating by open_time."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"unsupported interval {interval!r}; use one of {sorted(INTERVAL_MS)}")
    step = INTERVAL_MS[interval]
    start_ms, end_ms = to_ms(start), to_ms(end)

    rows: list[dict] = []
    cursor = start_ms
    while cursor < end_ms:
        raw = get_json(
            f"{base_url}/api/v3/klines",
            {"symbol": symbol, "interval": interval, "startTime": cursor, "endTime": end_ms, "limit": page_limit},
        )
        if not raw:
            break
        rows.extend(klines_to_rows(symbol, raw))
        next_cursor = int(raw[-1][0]) + step
        if next_cursor <= cursor or len(raw) < page_limit:
            break
        cursor = next_cursor
        if pause:
            time.sleep(pause)
    logger.info("fetched %d klines for %s %s", len(rows), symbol, interval)
    return rows


def fetch_klines_csv(
    symbols: list[str],
    interval: str,
    start,
    end,
    out_path: str,
    *,
    base_url: str = DEFAULT_BASE_URL,
    get_json: JsonGetter = http_get_json,
) -> pd.DataFrame:
    """Fetch several symbols and write one canonical price CSV."""
    all_rows: list[dict] = []
    for symbol in symbols:
        all_rows.extend(
            fetch_klines(symbol, interval, start, end, base_url=base_url, get_json=get_json)
        )
    frame = pd.DataFrame(all_rows, columns=PRICE_COLUMNS)
    if out_path:
        frame.to_csv(out_path, index=False)
    return frame
