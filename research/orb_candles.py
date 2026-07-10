"""Stock ORB with OR-candle shape filters (doji / hammer / shooting-star / strong body).

The user's idea: maybe the ORB works better when the opening-range candle has a certain
shape. Testable — the OR candle is complete at 09:35, so its shape is knowable at entry.

Two hard cautions, stated up front:

  1. The stock ORB died on SPREAD, not on trade selection. Real NBBO gave a median
     half-spread of 0.33R against a 0.088R edge. A candle filter changes WHICH trades you
     take; it cannot lower the per-trade spread. So every pattern here is reported BOTH
     gross and net of a 0.30R round-trip spread haircut (the measured reality). A pattern
     whose gross does not clear ~0.35R is dead on spread no matter how good it looks on
     bar data.

  2. Candlesticks are the most data-mineable signal in trading. So: a SMALL pre-specified
     set, walk-forward on each, the count of variants tried printed with a Bonferroni
     threshold. Only the out-of-sample half counts.

Patterns on the 09:30-09:35 OR candle, all standard definitions:
  doji          : |body| / range < 0.15        (indecision)
  strong body   : |body| / range > 0.70        (conviction)
  hammer        : lower wick > 2*body, upper wick < body, body in the upper half
  shooting star : upper wick > 2*body, lower wick < body, body in the lower half

Strategy underneath is unchanged (Zarattini/Barbon/Aziz, verbatim). 40 S&P-100 names,
2 years — enough to see an effect without the 200-name fetch.

    python research/orb_candles.py --symbols 40
"""

from __future__ import annotations

import argparse
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100  # noqa: E402
from intraday_momentum import fetch_bars  # noqa: E402
from orb_replication import daily_stats, sessions, simulate  # noqa: E402
from stocks_feasibility import _headers, _keys  # noqa: E402
import httpx  # noqa: E402

SPREAD_HAIRCUT = 0.30      # R, round trip — the measured real NBBO median on $200+ names


def classify(day) -> set[str]:
    o, c, h, lo = day["or_o"], day["or_c"], day["or_h"], day["or_l"]
    rng = h - lo
    if rng <= 0:
        return set()
    body = abs(c - o)
    upper = h - max(o, c)
    lower = min(o, c) - lo
    top = max(o, c)
    bot = min(o, c)
    tags = set()
    if body / rng < 0.15:
        tags.add("doji")
    if body / rng > 0.70:
        tags.add("strong_body")
    if lower > 2 * body and upper < body and bot > lo + 0.5 * rng:
        tags.add("hammer")
    if upper > 2 * body and lower < body and top < lo + 0.5 * rng:
        tags.add("shooting_star")
    return tags


def agg(rs):
    n = len(rs)
    if n < 2:
        return None
    sd = st.stdev(rs)
    return {"n": n, "mean": st.mean(rs), "win": sum(1 for x in rs if x > 0) / n,
            "t": st.mean(rs) / (sd / math.sqrt(n)) if sd else 0.0}


def wf_line(trades, pred, label, tried):
    sub = [t for t in trades if pred(t)]
    if len(sub) < 30:
        print(f"  {label:16s} n={len(sub)} (too few)")
        return
    sub.sort(key=lambda t: t["date"])
    mid = len(sub) // 2
    a = agg([t["R_net"] for t in sub])
    out = agg([t["R_net"] for t in sub[mid:]])
    out_hc = agg([t["R_net"] - SPREAD_HAIRCUT for t in sub[mid:]])
    tried[0] += 1
    print(f"  {label:16s} n={a['n']:<5d} gross meanR {a['mean']:+.3f}  "
          f"| OUT gross t={out['t']:+.2f}  "
          f"| OUT net-spread meanR {out_hc['mean']:+.3f} t={out_hc['t']:+.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--symbols", type=int, default=40)
    a = ap.parse_args()
    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    trades = []
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        for k, sym in enumerate(SP100[: a.symbols], 1):
            try:
                ds = daily_stats(sessions(fetch_bars(c, sym, start, end)))
            except Exception as exc:
                print(f"  {sym}: {exc}", file=sys.stderr)
                continue
            for d, day in ds.items():
                tr = simulate(day)
                if not tr:
                    continue
                tr.update(sym=sym, date=d.isoformat(), tags=classify(day))
                trades.append(tr)
            if k % 10 == 0:
                print(f"  … {k}/{a.symbols}, {len(trades)} trades", file=sys.stderr)

    if len(trades) < 500:
        print("too few")
        return 1
    trades.sort(key=lambda t: t["date"])

    print("=" * 82)
    print(f"STOCK ORB by OR-candle shape — {len({t['sym'] for t in trades})} names, "
          f"{len(trades)} trades")
    print(f"spread haircut applied to 'net-spread' = {SPREAD_HAIRCUT}R round trip "
          f"(measured NBBO median)\n")
    base = agg([t["R_net"] for t in trades])
    print(f"  baseline all trades: gross meanR {base['mean']:+.3f}  "
          f"(net of {SPREAD_HAIRCUT}R spread: {base['mean']-SPREAD_HAIRCUT:+.3f})\n")

    tried = [0]
    for tag in ("doji", "strong_body", "hammer", "shooting_star"):
        wf_line(trades, lambda t, tg=tag: tg in t["tags"], tag, tried)
    # frequency
    freq = defaultdict(int)
    for t in trades:
        for tg in t["tags"]:
            freq[tg] += 1
    print(f"\n  pattern frequency: {dict(freq)}  of {len(trades)}")
    print(f"  variants tried: {tried[0]}, Bonferroni t>"
          f"{abs(st.NormalDist().inv_cdf(0.025/max(tried[0],1))):.2f}")
    print("\nREAD: a pattern is only alive if its OUT net-spread meanR is clearly >0 with")
    print("t past the Bonferroni bar. Gross alone is the bar-data mirage that ignores spread.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
