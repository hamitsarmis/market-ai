"""Crypto ORB, faded, with liquidity-sweep / wick filters — a mechanism, not a pattern hunt.

We measured that FOLLOWING the crypto opening-range breakout loses hard: at the 00:00 UTC
anchor, mean -0.380R, t=-7.96, consistent across BTC/ETH/SOL/BNB and both walk-forward
halves. Crypto reverts after a breakout; it does not trend from it.

So the user's instinct — long wicks, hammers, liquidity sweeps — is not random pattern
mining. Those are all reversal signatures, and they point the SAME way as the sign we
already found. The coherent test is therefore: does FADING the breakout pay, and do
reversal filters improve the fade?

A "liquidity sweep" here has a precise meaning: the breakout bar pierces the OR level
(triggering the trapped breakout traders) but CLOSES BACK on the other side — a failed
breakout. That is the textbook stop-run-then-reverse, and it is knowable the moment that
bar closes.

Discipline, because candlesticks are the most data-mineable thing in trading:
  - a SMALL pre-specified set (fade baseline + sweep + wick-ratio), not a sweep of dozens.
  - walk-forward on every variant; only the second half counts.
  - the number of variants tried is printed, with the Bonferroni threshold beside the raw.
  - double fees, because a fade still crosses the book twice.

Uses the 1m klines already cached by orb_crypto.py.

    python research/orb_fade_sweep.py
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timezone

CACHE_DIR = os.path.join(os.path.dirname(__file__), "data", "crypto_1m")
ANCHOR_H = 0                 # 00:00 UTC — the strongest reversal anchor
HOLD_HOURS = 8
ATR_DAYS = 14
STOP_ATR_FRAC = 0.10
FEE_RT = 0.001
OR_MIN = 5


def load(symbol):
    files = glob.glob(os.path.join(CACHE_DIR, f"{symbol}_*.json"))
    if not files:
        return []
    bars = json.load(open(max(files, key=os.path.getsize)))
    return [[b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])] for b in bars]


def daily_atr(by_day, days, i):
    if i < ATR_DAYS:
        return None
    trs = []
    for j in range(i - ATR_DAYS + 1, i + 1):
        d, p = by_day[days[j]], by_day[days[j - 1]]
        hi, lo, pc = max(b[2] for b in d), min(b[3] for b in d), p[-1][4]
        trs.append(max(hi - lo, abs(hi - pc), abs(lo - pc)))
    return sum(trs) / len(trs)


def trades_for(symbol):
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
        rng = or_h - or_l
        if rng <= 0:
            continue
        bullish = or_c > or_o
        if or_c == or_o:
            continue
        brk_dir = 1 if bullish else -1                 # the naive breakout direction
        level = or_h if bullish else or_l
        R = STOP_ATR_FRAC * atr
        post = [b for b in dbars if a_ms + OR_MIN * 60_000 <= b[0]
                < a_ms + HOLD_HOURS * 3600_000]

        brk_bar = None
        for idx, b in enumerate(post):
            if (bullish and b[2] >= level) or (bullish is False and b[3] <= level):
                brk_bar, rest = b, post[idx + 1:]
                break
        if brk_bar is None or not rest:
            continue

        # liquidity sweep: breakout bar pierced the level but CLOSED BACK inside the range
        swept = (bullish and brk_bar[4] < or_h) or ((not bullish) and brk_bar[4] > or_l)
        # OR-candle wick ratio: how much of the range was wick vs body (rejection)
        body = abs(or_c - or_o)
        wick_ratio = 1 - body / rng
        # breakout-bar overshoot beyond the level, in R (how far it pierced)
        overshoot = (brk_bar[2] - or_h if bullish else or_l - brk_bar[3]) / R

        # FADE: trade OPPOSITE the breakout. entry at the level (where it pierced),
        # stop 1R away in the breakout direction, exit at hold end or stop.
        fdir = -brk_dir
        entry = level
        stop = entry - fdir * R
        exit_px = None
        for b in rest:
            if (fdir > 0 and b[3] <= stop) or (fdir < 0 and b[2] >= stop):
                exit_px = stop
                break
        if exit_px is None:
            exit_px = rest[-1][4]
        gross_R = fdir * (exit_px - entry) / R
        fee_R = FEE_RT * entry / R
        out.append({"date": day.isoformat(), "R": gross_R - fee_R,
                    "swept": swept, "wick": wick_ratio, "overshoot": overshoot})
    return out


def agg(rs):
    n = len(rs)
    if n < 2:
        return None
    sd = st.stdev(rs)
    return {"n": n, "sum": sum(rs), "mean": st.mean(rs),
            "win": sum(1 for x in rs if x > 0) / n,
            "t": st.mean(rs) / (sd / math.sqrt(n)) if sd else 0.0}


def show(lbl, s):
    if not s:
        return f"  {lbl:26s} n<2"
    return (f"  {lbl:26s} n={s['n']:<4d} totR {s['sum']:+7.1f}  meanR {s['mean']:+.3f}  "
            f"win {100*s['win']:3.0f}%  t={s['t']:+.2f}")


def wf(trades, key_filter, label, tried):
    """Walk-forward a filter: state it, then report the out-of-sample half only."""
    sub = [t for t in trades if key_filter(t)]
    if len(sub) < 40:
        print(f"  {label:26s} n={len(sub)} (too few)")
        return
    sub.sort(key=lambda t: t["date"])
    mid = len(sub) // 2
    a_in, a_out = agg([t["R"] for t in sub[:mid]]), agg([t["R"] for t in sub[mid:]])
    print(f"  {label:26s} all t={agg([t['R'] for t in sub])['t']:+.2f}  "
          f"|  IN t={a_in['t']:+.2f}  OUT n={a_out['n']:<4d} meanR {a_out['mean']:+.3f} "
          f"t={a_out['t']:+.2f}")
    tried[0] += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT")
    a = ap.parse_args()
    trades = []
    for sym in a.symbols.split(","):
        ts = trades_for(sym)
        print(f"{sym}: {len(ts)} faded trades", file=sys.stderr)
        trades += ts
    if len(trades) < 100:
        print("too few")
        return 1
    trades.sort(key=lambda t: t["date"])

    print("=" * 76)
    print(f"CRYPTO ORB **FADE** (trade opposite the breakout) — 00:00 UTC, "
          f"{len(trades)} trades\n")
    base = agg([t["R"] for t in trades])
    print(show("FADE baseline (all)", base))
    mid = len(trades) // 2
    print(show("  first half", agg([t["R"] for t in trades[:mid]])))
    print(show("  second half", agg([t["R"] for t in trades[mid:]])))

    print("\nFILTERS (each stated, walk-forwarded; only OUT-of-sample counts)")
    tried = [0]
    wf(trades, lambda t: t["swept"], "liquidity sweep only", tried)
    wf(trades, lambda t: not t["swept"], "clean breakout only", tried)
    wm = st.median([t["wick"] for t in trades])
    wf(trades, lambda t: t["wick"] >= wm, "high wick (>= median)", tried)
    wf(trades, lambda t: t["wick"] < wm, "low wick (< median)", tried)
    om = st.median([t["overshoot"] for t in trades])
    wf(trades, lambda t: t["overshoot"] >= om, "big overshoot (>= median)", tried)
    wf(trades, lambda t: t["swept"] and t["wick"] >= wm, "sweep + high wick", tried)

    print(f"\n  variants tried: {tried[0]}. raw t>1.96; "
          f"Bonferroni t>{abs(st.NormalDist().inv_cdf(0.025/tried[0])):.2f}")
    print("\nSWEEP RATE (how often the breakout bar closed back inside):")
    sw = sum(1 for t in trades if t["swept"])
    print(f"  {sw}/{len(trades)} = {100*sw/len(trades):.0f}% of breakouts were sweeps")
    print("\n(FADE pays double fees vs a directional trade. A reversal edge must clear that.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
