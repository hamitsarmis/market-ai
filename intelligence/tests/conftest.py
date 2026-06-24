"""Shared test helpers: build deterministic PriceSeries without a real exchange."""

from __future__ import annotations

import pandas as pd

from intelligence.prices import PriceSeries

START = "2024-01-01T00:00:00Z"


def ts(seconds: int = 0, start: str = START):
    """A UTC datetime ``seconds`` after ``start``."""
    return (pd.Timestamp(start) + pd.Timedelta(seconds=seconds)).to_pydatetime()


def build_series(
    closes,
    *,
    instrument: str = "BTCUSDT",
    start: str = START,
    interval_s: int = 60,
    highs=None,
    lows=None,
    opens=None,
    volumes=None,
) -> PriceSeries:
    """Construct a PriceSeries from close prices (highs/lows/volumes optional).

    Goes through ``from_frame`` (epoch-ms open_time) so the CSV parse path is
    exercised too.
    """
    n = len(closes)
    start_ts = pd.Timestamp(start)
    open_time_ms = [
        int((start_ts + pd.Timedelta(seconds=interval_s * i)).value // 1_000_000)
        for i in range(n)
    ]
    df = pd.DataFrame(
        {
            "open_time": open_time_ms,
            "open": list(closes) if opens is None else opens,
            "high": list(closes) if highs is None else highs,
            "low": list(closes) if lows is None else lows,
            "close": list(closes),
            "volume": [1.0] * n if volumes is None else volumes,
        }
    )
    return PriceSeries.from_frame(df, instrument, interval_s=interval_s)
