"""Does the MSS verdict depend on the chart timeframe?

Everything so far ran on 5m (the user's original spec). This resamples the SAME
full-history 5m cache to 15m/30m/1h and runs the CANONICAL session_sweep_mss.run()
unchanged — exactly what switching the TradingView chart timeframe does to the Pine
script: pivots stay 5/5 bars, sweep expiry stays 15 bars, so their wall-clock spans
scale with the timeframe (that is the faithful behavior, not a bug).

Resampling: UTC-aligned buckets, open=first/high=max/low=min/close=last, final
(possibly partial) bucket dropped. Sanity invariants asserted per symbol.

    python research/mss_timeframes.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import FEE_RT, SYMS, run  # noqa: E402
from mss_full_backtest import CACHE  # noqa: E402

TFS = [5, 15, 30, 60]


def resample(bars: list[list], mins: int) -> list[list]:
    if mins == 5:
        return bars
    w = mins * 60_000
    out: list[list] = []
    cur = None
    for b in bars:
        key = b[0] - (b[0] % w)
        if cur is None or cur[0] != key:
            if cur:
                out.append(cur)
            cur = [key, b[1], b[2], b[3], b[4]]
        else:
            cur[2] = max(cur[2], b[2])
            cur[3] = min(cur[3], b[3])
            cur[4] = b[4]
    # drop the final bucket: it may be partial (a forming bar, in live terms)
    return out


def agg(xs: list[float], fee: float) -> dict | None:
    net = [x - fee for x in xs]
    m = len(net)
    if m < 2:
        return None
    sd = st.stdev(net)
    w = [x for x in net if x > 0]
    lo = [-x for x in net if x < 0]
    return {"n": m, "mean": 1e4 * st.mean(net), "tot": 100 * sum(net),
            "pf": sum(w) / sum(lo) if lo else float("inf"), "win": len(w) / m,
            "t": st.mean(net) / (sd / math.sqrt(m)) if sd else 0.0}


def line(lbl: str, s: dict | None) -> str:
    if not s:
        return f"  {lbl:14s} n<2"
    return ("  {:14s} n={:<4d} ort {:+7.1f}bps  tot {:+7.1f}%  PF {:4.2f}  "
            "win {:3.0f}%  t={:+5.2f}".format(
                lbl, s["n"], s["mean"], s["tot"], s["pf"], 100 * s["win"], s["t"]))


def main() -> int:
    data = {}
    for sym in SYMS:
        path = os.path.join(CACHE, f"{sym}.json")
        if os.path.exists(path):
            data[sym] = json.load(open(path))

    for mins in TFS:
        allx = []
        nsym = 0
        for sym, bars5 in data.items():
            bars = resample(bars5, mins)
            if mins != 5:
                w = mins * 60_000
                assert all(b[0] % w == 0 for b in bars)
                assert all(b[2] >= max(b[1], b[4]) and b[3] <= min(b[1], b[4])
                           for b in bars)
                assert all(y[0] > x[0] for x, y in zip(bars, bars[1:]))
            if len(bars) < 500:
                continue
            nsym += 1
            allx += [t["ret"] for t in run(bars)]
        print(f"\n== {mins}m  ({nsym} sembol) ==")
        print(line("brüt", agg(allx, 0.0)))
        print(line(f"net @{1e4*FEE_RT:.0f}bps", agg(allx, FEE_RT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
