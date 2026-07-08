"""Tick-approximate take-profit / stop-loss exit simulation over minute klines.

The dry-run trades exit at a fixed 5m checkpoint, which leaves favorable moves on
the table (observed MFE > realized P&L). This walks each trade's post-entry minute
bars and applies a TP / SL / max-hold rule against the REAL intra-trade price path
(bar highs/lows), not just the 4 checkpoints — so we can measure whether locking
gains earlier beats the fixed exit.

Assumptions (documented so the numbers aren't over-trusted):
- Fills happen exactly at the TP/SL level (no slippage) — optimistic.
- If a single 1m bar's range spans BOTH the TP and the SL, we can't know which came
  first, so we assume SL filled first (conservative / worst case).
- If neither is hit within max_hold_bars, exit at that bar's close (time exit).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

Direction = Literal["bullish", "bearish", "neutral"]


@dataclass
class Bar:
    high: float
    low: float
    close: float


@dataclass
class ExitResult:
    ret: float  # direction-adjusted return at exit (BEFORE fees)
    reason: str  # "tp" | "sl" | "time"
    bars_held: int


def simulate_tp_sl(
    bars: Sequence[Bar],
    entry: float,
    direction: Direction,
    *,
    tp: float,  # take-profit fraction, e.g. 0.008 == +0.8%
    sl: float,  # stop-loss fraction, e.g. 0.005 == -0.5%
    max_hold_bars: int,  # time-exit if neither level is hit within this many bars
    same_bar: str = "sl",  # tie-break when one bar's range spans BOTH: "sl" (worst) | "tp" (best)
) -> ExitResult:
    """Walk post-entry bars; exit on the first TP or SL touch, else at max-hold close.

    ``same_bar`` bounds the unknowable intrabar order: "sl" is the conservative
    (worst-case) reading, "tp" the optimistic — run both to bracket the true result.
    """
    if entry <= 0 or direction == "neutral" or not bars:
        return ExitResult(0.0, "time", 0)

    sign = 1.0 if direction == "bullish" else -1.0
    horizon = bars[:max_hold_bars]
    for i, bar in enumerate(horizon, start=1):
        # favorable = best direction-adjusted excursion reachable this bar;
        # adverse = worst. For a long, up is favorable; for a short, down is.
        if direction == "bullish":
            fav = (bar.high - entry) / entry
            adv = (bar.low - entry) / entry
        else:
            fav = (entry - bar.low) / entry
            adv = (entry - bar.high) / entry

        hit_tp = fav >= tp
        hit_sl = adv <= -sl
        if hit_tp and hit_sl:  # both in one bar — order unknown; caller-chosen tie-break
            return (
                ExitResult(tp, "tp", i) if same_bar == "tp" else ExitResult(-sl, "sl", i)
            )
        if hit_sl:
            return ExitResult(-sl, "sl", i)
        if hit_tp:
            return ExitResult(tp, "tp", i)

    # neither hit within the window → exit at the last bar's close (time exit)
    last = horizon[-1]
    return ExitResult(sign * (last.close - entry) / entry, "time", len(horizon))
