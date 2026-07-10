"""Does the ORB edge survive the slippage the paper never modelled?

`orb_wide.py` replicated Zarattini/Barbon/Aziz on 198 names: 74,177 trades, +0.088R per
trade, t=+8.34. That is a real, independently reproduced result. The paper charges
$0.0035/share commission (IBKR Pro Tiered) and nothing else.

But R is small. R = 10% of ATR(14). On a $100 stock with a $2 ATR, R = $0.20, so the
edge is 0.088 x $0.20 = **1.8 cents per share**. And both legs are stop orders:

  ENTRY is a buy-stop at the OR high. A stop order becomes a market order when touched;
        it fills at or above the trigger, never below.
  EXIT is a stop-market at entry -1R. In a fast move it fills BELOW the stop, so the
        loss is more than 1R. This is the asymmetry that kills tight-stop systems, and
        it is invisible in a bar backtest, which assumes both fill exactly at the level.

So a single cent of adverse fill per leg is 2 cents against 1.8 cents of edge.

This script re-derives every trade, keeps R in DOLLARS, and sweeps the per-share slippage.
It charges slippage against the trader on both legs — worse entry, worse stop — and leaves
end-of-day exits with half the slippage, since a market-on-close is a queued auction fill
rather than a stop sweeping the book.

    net_R = (gross_dollars - slip_entry - slip_exit) / R_dollars - 2*commission/R_dollars

Trades are cached to disk on the first run, so the sweep afterwards is instantaneous.

    python research/orb_slippage.py --symbols 200
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from intraday_momentum import fetch_bars  # noqa: E402
from orb_replication import COMMISSION_PER_SHARE, daily_stats, sessions, simulate  # noqa: E402
from orb_wide import liquid_universe  # noqa: E402
from stocks_feasibility import _headers, _keys  # noqa: E402

CACHE = os.path.join(os.path.dirname(__file__), "data", "orb_trades.json")
SLIPS = [0.0, 0.002, 0.005, 0.010, 0.020, 0.030]     # dollars per share, per leg


def build(days: int, n_symbols: int) -> list[dict]:
    if os.path.exists(CACHE):
        rows = json.load(open(CACHE))
        print(f"cached: {len(rows):,} trades", file=sys.stderr)
        return rows

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=days)
    rows = []
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        universe = liquid_universe(c, start, n_symbols)
        for k, sym in enumerate(universe, 1):
            try:
                ds = daily_stats(sessions(fetch_bars(c, sym, start, end)))
            except Exception as exc:
                print(f"  {sym}: {exc}", file=sys.stderr)
                continue
            for d, day in ds.items():
                tr = simulate(day)
                if not tr:
                    continue
                rows.append({
                    "sym": sym, "date": d.isoformat(), "tag": tr["tag"],
                    "R_gross": tr["R_gross"],          # in units of R, before any cost
                    "R_dollars": tr["R_dollars"],      # what 1R is worth per share
                    "entry": tr["entry"], "dir": tr["dir"],
                    "mfe": tr["mfe"], "mae": tr["mae"],
                    "mfe_nostop": tr["mfe_nostop"], "mae_nostop": tr["mae_nostop"],
                })
            if k % 20 == 0:
                print(f"  … {k}/{len(universe)}, {len(rows)} trades", file=sys.stderr)
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(rows, open(CACHE, "w"))
    return rows


def net_R(t: dict, slip: float) -> float:
    """Slippage in dollars/share, charged against the trader.

    entry stop: fills `slip` worse.
    stop exit : fills `slip` worse (a stop sweeping a fast book).
    eod exit  : half, an auction fill rather than a sweep.
    """
    R = t["R_dollars"]
    exit_slip = slip if t["tag"] == "stop" else 0.5 * slip
    cost = 2 * COMMISSION_PER_SHARE + slip + exit_slip
    return t["R_gross"] - cost / R


def agg(rs):
    n = len(rs)
    if n < 2:
        return None
    sd = st.stdev(rs)
    return {"n": n, "sum": sum(rs), "mean": st.mean(rs),
            "win": sum(1 for x in rs if x > 0) / n,
            "t": st.mean(rs) / (sd / math.sqrt(n)) if sd else 0.0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--symbols", type=int, default=200)
    a = ap.parse_args()

    trades = build(a.days, a.symbols)
    if len(trades) < 1000:
        print("too few trades")
        return 1
    trades.sort(key=lambda t: t["date"])

    Rs = [t["R_dollars"] for t in trades]
    px = [t["entry"] for t in trades]
    print(f"{len(trades):,} trades, {len({t['sym'] for t in trades})} names")
    print(f"  1R in dollars: median ${st.median(Rs):.3f}  "
          f"p10 ${sorted(Rs)[len(Rs)//10]:.3f}  p90 ${sorted(Rs)[9*len(Rs)//10]:.3f}")
    print(f"  entry price:   median ${st.median(px):.2f}")
    print(f"  1R as % of price: median {100*st.median([t['R_dollars']/t['entry'] for t in trades]):.3f}%")
    print(f"\n  A one-cent adverse fill is {100*0.01/st.median(Rs):.0f}% of the median R.\n")

    print("SLIPPAGE SWEEP (per share, per leg; stop exits pay full, EoD exits pay half)")
    print(f"  {'slip/leg':>10s} {'meanR':>9s} {'totalR':>10s} {'win':>6s} {'t':>7s}   verdict")
    for slip in SLIPS:
        s = agg([net_R(t, slip) for t in trades])
        v = ("edge holds" if s["t"] > 3 else
             "marginal" if s["t"] > 1.96 else
             "GONE" if s["mean"] > 0 else "NEGATIVE")
        print(f"  ${slip:>8.3f} {s['mean']:>+9.4f} {s['sum']:>+10.1f} "
              f"{100*s['win']:>5.0f}% {s['t']:>+7.2f}   {v}")

    # where does it cross zero?
    lo, hi = 0.0, 0.10
    for _ in range(40):
        mid = (lo + hi) / 2
        if agg([net_R(t, mid) for t in trades])["mean"] > 0:
            lo = mid
        else:
            hi = mid
    print(f"\n  break-even slippage: ${lo:.4f} per share per leg "
          f"({100*lo/st.median(px):.4f}% of a median-priced share)")

    print("\nBY PRICE BUCKET at 1 cent slippage (cheap stocks have a smaller R in dollars)")
    trades.sort(key=lambda t: t["entry"])
    q = len(trades) // 4
    for i, lbl in enumerate(["cheapest 25%", "25-50%", "50-75%", "priciest 25%"]):
        part = trades[i * q:(i + 1) * q] if i < 3 else trades[3 * q:]
        s = agg([net_R(t, 0.01) for t in part])
        medp = st.median([t["entry"] for t in part])
        medR = st.median([t["R_dollars"] for t in part])
        print(f"  {lbl:14s} medPx ${medp:>7.2f}  medR ${medR:>5.3f}  "
              f"n={s['n']:<6d} meanR {s['mean']:+.4f}  t={s['t']:+6.2f}")

    print("\nWALK-FORWARD at 1 cent (the number the paper does not report)")
    trades.sort(key=lambda t: t["date"])
    mid = len(trades) // 2
    for lbl, part in (("first half", trades[:mid]), ("second half", trades[mid:])):
        s = agg([net_R(t, 0.01) for t in part])
        print(f"  {lbl:12s} n={s['n']:<6d} meanR {s['mean']:+.4f}  totR {s['sum']:+8.1f}  "
              f"t={s['t']:+.2f}")

    print("\nCONCENTRATION at 1 cent")
    nets = sorted([net_R(t, 0.01) for t in trades], reverse=True)
    tot = sum(nets)
    if tot > 0:
        for k in (10, 100):
            print(f"  best {k:>3d} trades = {100*sum(nets[:k])/tot:.0f}% of the total")
    return 0


if __name__ == "__main__":
    sys.exit(main())
