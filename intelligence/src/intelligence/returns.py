"""Forward returns from price, and direction adjustment.

``forward_returns`` is the raw price move from the news time to each horizon.
``apply_direction`` turns it into strategy PnL: long a bullish call, short a
bearish one, skip neutral. The backtest's edge metrics aggregate the
direction-adjusted values.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Optional

from .contracts import HORIZON_SECONDS, RETURN_HORIZONS, Direction
from .prices import PriceSeries


def forward_returns(
    series: PriceSeries, t0, horizons: tuple[str, ...] = RETURN_HORIZONS
) -> dict[str, Optional[float]]:
    """Raw forward return (exit-entry)/entry at each horizon. None where price is
    unavailable (entry or exit out of data range)."""
    entry = series.price_at(t0)
    result: dict[str, Optional[float]] = {}
    for h in horizons:
        if entry is None or entry == 0.0:
            result[h] = None
            continue
        exit_price = series.price_at(t0 + timedelta(seconds=HORIZON_SECONDS[h]))
        result[h] = None if exit_price is None else (exit_price - entry) / entry
    return result


def apply_direction(
    returns: dict[str, Optional[float]], direction: Direction
) -> dict[str, Optional[float]]:
    """Sign raw returns by trade direction. Neutral → all None (not traded)."""
    if direction == "bullish":
        sign = 1.0
    elif direction == "bearish":
        sign = -1.0
    else:
        return {h: None for h in returns}
    return {h: (None if r is None else sign * r) for h, r in returns.items()}
