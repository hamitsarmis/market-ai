"""Crypto ORB fade: does a wider stop let the real reversion clear the fixed fee?

The fade (trade opposite the 00:00 UTC breakout) has a REAL gross reversion edge, but net
of the 0.10% round-trip fee it loses. I earlier said "widen R so fee/R shrinks" — that was
the wrong unit. The fee is a FIXED ~10bps of notional, independent of the stop. R-multiples
just rescale it. The honest question is in RETURN:

    does the fade's gross return (bps) exceed the fixed ~10bps round-trip fee?

Currently the gross reversion is only a few bps, below the fee. A wider stop changes WHICH
trades stop out prematurely: if the reversion is real and just needs room, a wider stop
lets more of it be captured before an EoD exit — raising gross return. Or it doesn't, and
the wider losses cancel it. Only the data decides.

So this sweeps the stop width and reports everything in RETURN, net of the fee, with a
walk-forward. Same fade logic, same cached 1m data. Hold and anchor fixed; only the stop
moves, so this is one parameter, not a grid hunt.

    python research/orb_fade_stop.py
"""

from __future__ import annotations

import argparse
import math
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timezone

sys.path.insert(0, __import__("os").path.dirname(__file__))
from orb_fade_sweep import ANCHOR_H, ATR_DAYS, HOLD_HOURS, OR_MIN, daily_atr, load  # noqa

FEE_RT = 0.001                       # 0.10% round trip, a fixed fraction of notional
STOP_FRACS = [0.10, 0.25, 0.50, 1.00, 2.00]   # of the 14-day ATR


def fade_trades(symbol, stop_frac):
    bars = load(symbol)
    if not bars:
        return []
    by_day = defaultdict(list)
    for b in bars:
        by_day[datetime.fromtimestamp(b[0] / 1000, timezone.utc).date()].append(b)
    days = sorted(by_day)
    out = []
    for i, day in enumerate(days):
        atr = daily_atr(by_day, days, i)
        if not atr or atr <= 0:
            continue
        dbars = by_day[day]
        a_ms = int(datetime(day.year, day.month, day.day, ANCHOR_H, tzinfo=timezone.utc)
                   .timestamp() * 1000)
        orb = [b for b in dbars if a_ms <= b[0] < a_ms + OR_MIN * 60_000]
        if len(orb) < OR_MIN:
            continue
        or_o, or_c = orb[0][1], orb[-1][4]
        or_h, or_l = max(b[2] for b in orb), min(b[3] for b in orb)
        if or_c == or_o:
            continue
        bullish = or_c > or_o
        level = or_h if bullish else or_l
        stop_dist = stop_frac * atr
        post = [b for b in dbars if a_ms + OR_MIN * 60_000 <= b[0]
                < a_ms + HOLD_HOURS * 3600_000]
        brk_i = None
        for idx, b in enumerate(post):
            if (bullish and b[2] >= level) or ((not bullish) and b[3] <= level):
                brk_i, rest = idx, post[idx + 1:]
                break
        if brk_i is None or not rest:
            continue
        fdir = -1 if bullish else 1            # fade the breakout
        entry = level
        stop = entry - fdir * stop_dist
        exit_px = None
        for b in rest:
            if (fdir > 0 and b[3] <= stop) or (fdir < 0 and b[2] >= stop):
                exit_px = stop
                break
        if exit_px is None:
            exit_px = rest[-1][4]
        gross_ret = fdir * (exit_px - entry) / entry     # fraction of notional
        out.append({"date": day.isoformat(), "gross": gross_ret,
                    "net": gross_ret - FEE_RT})
    return out


def agg_bps(rows, key):
    xs = [r[key] for r in rows]
    n = len(xs)
    if n < 2:
        return None
    sd = st.stdev(xs)
    return {"n": n, "mean_bps": 1e4 * st.mean(xs), "sum_pct": 100 * sum(xs),
            "win": sum(1 for x in xs if x > 0) / n,
            "t": st.mean(xs) / (sd / math.sqrt(n)) if sd else 0.0}


def line(lbl, s):
    if not s:
        return f"  {lbl:20s} n<2"
    return (f"  {lbl:20s} n={s['n']:<4d}  mean {s['mean_bps']:+6.2f}bps  "
            f"total {s['sum_pct']:+6.1f}%  win {100*s['win']:3.0f}%  t={s['t']:+.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT")
    a = ap.parse_args()
    syms = a.symbols.split(",")

    print("=" * 78)
    print("CRYPTO ORB FADE — stop-width sweep, everything in RETURN (fee = 10bps fixed)")
    print(f"anchor 00:00 UTC, hold {HOLD_HOURS}h, fade the breakout\n")
    print(f"  fee is a fixed {1e4*FEE_RT:.0f}bps round trip. The gross must beat it.\n")

    for sf in STOP_FRACS:
        allrows = []
        for sym in syms:
            allrows += fade_trades(sym, sf)
        allrows.sort(key=lambda r: r["date"])
        g = agg_bps(allrows, "gross")
        nt = agg_bps(allrows, "net")
        mid = len(allrows) // 2
        out = agg_bps(allrows[mid:], "net")
        print(f"stop = {sf:.2f} x ATR")
        print(line("  gross", g))
        print(line("  net (fee 10bps)", nt))
        print(line("  net OUT-of-sample", out))
        print()

    print("READ: gross > 10bps means the reversion clears the fee. Then net t>2 and a")
    print("positive OUT-of-sample half are what make it real, not a fitted stop.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
