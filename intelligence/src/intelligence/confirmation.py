"""Confirmation-policy simulation (policy/confirmation-policy.md, §"criteria").

Given a price series, the news time, and the bias direction, decide whether the
move confirms before the deadline. All three criteria must pass within the window:

1. micro-range breakout beyond the pre-news reference range (+ bps buffer),
2. short-term momentum in the bias direction at the breakout moment,
3. volume at the breakout ≥ ``volume_mult`` × the pre-news average.

The SAME :class:`~intelligence.config.PolicyConfig` drives this and (later) the
live orchestrator — one config source, no copies.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from .config import PolicyConfig
from .contracts import Direction
from .prices import PriceSeries


@dataclass
class ConfirmationOutcome:
    confirmed: bool
    confirmed_at: Optional[datetime] = None
    trigger: Optional[str] = None
    price_at_signal: Optional[float] = None
    price_at_confirm: Optional[float] = None


def passes_trigger(
    direction: Direction, confidence: float, event_type: str, policy: PolicyConfig
) -> bool:
    """Policy trigger (ANALYZED -> PENDING_CONFIRMATION). One definition for the live
    orchestrator and the backtest, so the rule never diverges."""
    return (
        direction != "neutral"
        and confidence >= policy.min_confidence
        and event_type in policy.tradable_event_types
    )


def simulate_confirmation(
    series: PriceSeries,
    t0: datetime,
    direction: Direction,
    policy: PolicyConfig,
) -> ConfirmationOutcome:
    price_at_signal = series.price_at(t0)
    outcome = ConfirmationOutcome(confirmed=False, price_at_signal=price_at_signal)

    if direction == "neutral" or price_at_signal is None:
        return outcome

    ref_start = t0 - timedelta(seconds=policy.pre_news_lookback_seconds)
    ref_high, ref_low = series.high_low_between(ref_start, t0)
    base_volume = series.mean_volume_between(ref_start, t0)
    if ref_high is None or ref_low is None:
        return outcome

    buffer = policy.breakout_buffer_bps / 10_000.0
    up_level = ref_high * (1.0 + buffer)
    down_level = ref_low * (1.0 - buffer)
    deadline = t0 + timedelta(seconds=policy.window_seconds)

    for t, _open, high, low, close, volume in series.iter_between(t0, deadline):
        # 1) breakout in the bias direction
        if direction == "bullish":
            if not high >= up_level:
                continue
        else:  # bearish
            if not low <= down_level:
                continue

        # 2) momentum in the bias direction at the breakout moment
        momentum = series.momentum(t, policy.momentum_lookback_seconds)
        if momentum is None:
            continue
        if direction == "bullish" and not momentum > 0:
            continue
        if direction == "bearish" and not momentum < 0:
            continue

        # 3) volume surge (skip the check only if we have no baseline)
        if base_volume is not None and base_volume > 0.0:
            if not volume >= policy.volume_mult * base_volume:
                continue

        outcome.confirmed = True
        outcome.confirmed_at = t
        outcome.trigger = "breakout+momentum+volume"
        outcome.price_at_confirm = close
        return outcome

    return outcome
