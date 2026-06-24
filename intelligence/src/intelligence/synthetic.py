"""Synthetic dataset with a planted edge — for the offline smoke test / demo.

Generates news events plus per-instrument 1-minute klines where each tradable
event injects a persistent drift in its planted direction (plus a volume bump, so
the confirmation criteria can fire). A "perfect" interpreter
(:func:`synthetic_interpret_fn`) reads the planted truth from ``NewsEvent.raw``, so
the backtest should show a clear positive edge and a positive confidence↔return
correlation. This validates the *pipeline*, not real-world alpha.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from .contracts import InterpretedSignal, NewsEvent
from .prices import PriceSeries, PriceStore

TRADABLE_TYPES = ("macro_regime", "exploit", "depeg", "regulation")
_START = pd.Timestamp("2024-01-01T00:00:00Z")


def make_synthetic_dataset(
    *,
    n_events: int = 24,
    seed: int = 7,
    instruments: tuple[str, ...] = ("BTCUSDT", "ETHUSDT"),
):
    """Return ``(news_list, price_store, planted)``.

    ~1/4 of events are non-tradable ``listing`` and ~1/7 are ``neutral`` (no drift),
    so the number of triggered signals is meaningfully below ``n_events``.
    """
    rng = np.random.default_rng(seed)
    pre_min = 300
    spacing_min = 360
    total_min = pre_min + n_events * spacing_min + 300

    drift = {inst: np.zeros(total_min) for inst in instruments}
    base = {
        inst: 100.0 * np.cumprod(1.0 + rng.normal(0.0, 0.0002, total_min))
        for inst in instruments
    }
    vol_bump_at: dict[str, list[int]] = {inst: [] for inst in instruments}

    news_list: list[NewsEvent] = []
    planted: list[dict] = []
    for i in range(n_events):
        inst = instruments[i % len(instruments)]
        te_min = pre_min + i * spacing_min

        if i % 4 == 0:
            event_type, direction, tradable = "listing", str(
                rng.choice(["bullish", "bearish"])
            ), False
            mag = float(rng.uniform(0.015, 0.03))
        elif i % 7 == 0:
            event_type = str(rng.choice(TRADABLE_TYPES))
            direction, tradable, mag = "neutral", False, 0.0
        else:
            event_type = str(rng.choice(TRADABLE_TYPES))
            direction = str(rng.choice(["bullish", "bearish"]))
            tradable, mag = True, float(rng.uniform(0.015, 0.03))

        sign = {"bullish": 1.0, "bearish": -1.0, "neutral": 0.0}[direction]
        for k in range(1, total_min - te_min):
            ramp = min(k, 60) / 60.0
            drift[inst][te_min + k] += sign * mag * ramp
        vol_bump_at[inst].append(te_min)

        confidence = (
            float(np.clip(0.6 + (mag - 0.015) / 0.015 * 0.3, 0.0, 1.0))
            if direction != "neutral"
            else 0.3
        )
        published = (_START + pd.Timedelta(minutes=te_min)).to_pydatetime()
        news_list.append(
            NewsEvent(
                id=f"syn-{i:03d}",
                source="synthetic",
                received_at=published,
                published_at=published,
                title=f"[{event_type}] synthetic {direction} move on {inst}",
                symbols=[inst],
                raw={
                    "planted_direction": direction,
                    "planted_confidence": confidence,
                    "planted_event_type": event_type,
                    "planted_instrument": inst,
                },
            )
        )
        planted.append(
            {
                "instrument": inst,
                "direction": direction,
                "event_type": event_type,
                "tradable": tradable,
                "magnitude": mag,
            }
        )

    series_map: dict[str, PriceSeries] = {}
    for inst in instruments:
        price = base[inst] * np.exp(drift[inst])
        volume = np.abs(rng.normal(1.0, 0.1, total_min)) + 0.5
        for te_min in vol_bump_at[inst]:
            volume[te_min : te_min + 5] *= 3.0
        open_ = np.concatenate([[price[0]], price[:-1]])
        times_ms = [
            int((_START + pd.Timedelta(minutes=t)).value // 1_000_000)
            for t in range(total_min)
        ]
        frame = pd.DataFrame(
            {
                "open_time": times_ms,
                "open": open_,
                "high": price * 1.0003,
                "low": price * 0.9997,
                "close": price,
                "volume": volume,
            }
        )
        series_map[inst] = PriceSeries.from_frame(frame, inst, interval_s=60)

    return news_list, PriceStore(series_map), planted


def synthetic_interpret_fn(news: NewsEvent) -> InterpretedSignal:
    """A 'perfect' interpreter that reads the planted truth — no API call."""
    raw = news.raw
    confidence = float(raw["planted_confidence"])
    return InterpretedSignal(
        impact="high" if confidence >= 0.7 else "medium",
        event_type=raw["planted_event_type"],
        instrument=raw["planted_instrument"],
        direction=raw["planted_direction"],
        confidence=confidence,
        horizon="intraday",
        rationale="synthetic planted signal",
    )
