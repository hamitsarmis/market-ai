"""Is the downgrade edge diversified, or is it a story about a few names?

The out-of-sample result survives a real measured spread: n=129, +5.92%, PF 1.21, and
34/61 names net-positive. But "34 of 61 positive" is 56% — barely off a coin flip — and it
says nothing about where the money is. The exploit strategy had 43 profitable-looking
trades whose top 3 were 41% of the P&L, and AMD's momentum grid was 9/9 positive on the
one symbol that inspired it.

So: concentration, the way it kills a strategy.

  - how much of the total comes from the best 1 / 3 / 5 symbols?
  - drop the single best symbol. Does the edge survive?
  - drop the best trade. The best 3 trades.
  - is the median symbol positive, or is the mean carried by a tail?
  - jackknife: leave out each symbol in turn; how many leave-one-out totals stay positive?

A diversified edge barely moves when you remove any one name. A story about one name
collapses.

Reuses the walk-forward's fitted cell (TP 1.0% / SL 1.0%, fitted on the first half only)
and the per-trade measured half-spread, so nothing here is re-fitted.

    python research/downgrade_concentration.py --days 730
"""

from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_real_spread import half_spread, simulate  # noqa: E402
from downgrade_walkforward import (  # noqa: E402
    CLOSE, LATENCY_S, MAX_HOLD_MIN, OPEN, SP100, aware, bars_after, fetch_news, is_downgrade,
)
from stocks_feasibility import _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
CACHE = os.path.join(os.path.dirname(__file__), ".cache_downgrade_trades.json")
TP, SL = 0.010, 0.010     # fitted on the FIRST half only; not re-fitted here


def stats(nets):
    n = len(nets)
    if n == 0:
        return None
    w = [x for x in nets if x > 0]
    gl = -sum(x for x in nets if x < 0)
    return {"n": n, "net": sum(nets), "win": len(w) / n,
            "pf": (sum(w) / gl) if gl > 0 else float("inf")}


def line(label, s):
    if not s:
        return f"  {label:34s} n=0"
    return (f"  {label:34s} n={s['n']:<4d} net {100*s['net']:+7.2f}%  "
            f"win {100*s['win']:3.0f}%  PF {s['pf']:.2f}")


def build(days: int) -> list[dict]:
    if os.path.exists(CACHE):
        return json.load(open(CACHE))
    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=days)
    out = []
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        news = fetch_news(c, SP100, start, end)
        events = {}
        for n in news:
            if not is_downgrade(n["headline"]):
                continue
            t = aware(n["created_at"])
            et = t.astimezone(ET)
            if not (OPEN <= et.time() <= time(15, 0)) or et.weekday() >= 5:
                continue
            for sym in n.get("symbols", []):
                if sym not in SP100:
                    continue
                k = (sym, et.date().isoformat())
                if k not in events or t < events[k]["t"]:
                    events[k] = {"t": t, "sym": sym, "h": n["headline"][:56]}
        evs = sorted(events.values(), key=lambda e: e["t"])
        for i, e in enumerate(evs, 1):
            t_entry = e["t"] + timedelta(seconds=LATENCY_S)
            bs = bars_after(c, e["sym"], t_entry, MAX_HOLD_MIN)
            bs = [b for b in bs if aware(b["t"]) >= t_entry
                  and aware(b["t"]).astimezone(ET).time() <= CLOSE]
            if len(bs) < 3 or bs[0]["o"] <= 0:
                continue
            hs = half_spread(c, e["sym"], t_entry)
            if hs is None:
                continue
            r, tag, _b = simulate(bs[1:], bs[0]["o"], TP, SL)
            out.append({"t": e["t"].isoformat(), "sym": e["sym"], "gross": r,
                        "cost": 2 * hs, "net": r - 2 * hs, "tag": tag, "h": e["h"]})
            if i % 25 == 0:
                print(f"  … {i}/{len(evs)}", file=sys.stderr)
    json.dump(out, open(CACHE, "w"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    a = ap.parse_args()
    trades = build(a.days)
    trades.sort(key=lambda t: t["t"])
    oos = trades[len(trades) // 2:]        # the same second half the walk-forward evaluated
    print(f"{len(trades)} trades, out-of-sample half = {len(oos)}  "
          f"(TP {100*TP:.1f}% / SL {100*SL:.1f}%, fitted on the first half only)\n")

    nets = [t["net"] for t in oos]
    base = stats(nets)
    print(line("OUT-OF-SAMPLE, all", base))

    per = defaultdict(list)
    for t in oos:
        per[t["sym"]].append(t["net"])
    tot = {s: sum(v) for s, v in per.items()}
    ranked = sorted(tot.items(), key=lambda kv: -kv[1])

    print(f"\n{len(per)} symbols. best and worst:")
    for s, v in ranked[:5]:
        print(f"  {s:6s} n={len(per[s]):2d}  {100*v:+6.2f}%")
    print("  …")
    for s, v in ranked[-3:]:
        print(f"  {s:6s} n={len(per[s]):2d}  {100*v:+6.2f}%")

    total = base["net"]
    print("\nCONCENTRATION — share of the total from the best symbols")
    for k in (1, 3, 5):
        share = sum(v for _s, v in ranked[:k])
        print(f"  best {k:>2d} symbol(s): {100*share:+6.2f}%  = {100*share/total:5.0f}% of the total")

    print("\nDROP-ONE — does the edge survive removing its best contributor?")
    for k in (1, 2, 3):
        drop = {s for s, _v in ranked[:k]}
        s2 = stats([t["net"] for t in oos if t["sym"] not in drop])
        print(line(f"drop best {k} symbol(s)", s2))

    by_trade = sorted(oos, key=lambda t: -t["net"])
    print("\nDROP-ONE — best individual trades")
    for k in (1, 3, 5):
        drop = {id(t) for t in by_trade[:k]}
        s2 = stats([t["net"] for t in oos if id(t) not in drop])
        print(line(f"drop best {k} trade(s)", s2))
    print("  best trades were:")
    for t in by_trade[:3]:
        print(f"    {100*t['net']:+5.2f}%  {t['sym']:6s} {t['tag']:4s}  {t['h']}")

    print("\nDISTRIBUTION ACROSS SYMBOLS")
    vals = list(tot.values())
    pos = sum(1 for v in vals if v > 0)
    print(f"  {pos}/{len(vals)} names net-positive ({100*pos/len(vals):.0f}%)")
    print(f"  mean per name {100*st.mean(vals):+.3f}%   median per name "
          f"{100*st.median(vals):+.3f}%   <-- if median <= 0, the mean is a tail")

    print("\nJACKKNIFE — leave out each symbol in turn")
    loo = []
    for s in per:
        s2 = stats([t["net"] for t in oos if t["sym"] != s])
        loo.append((s, s2["net"], s2["pf"]))
    stay = sum(1 for _s, v, _p in loo if v > 0)
    pf_stay = sum(1 for _s, _v, p in loo if p > 1.0)
    print(f"  {stay}/{len(loo)} leave-one-out totals stay positive")
    print(f"  {pf_stay}/{len(loo)} leave-one-out PFs stay above 1.0")
    worst = min(loo, key=lambda x: x[1])
    print(f"  most damaging removal: {worst[0]} → net {100*worst[1]:+.2f}%, PF {worst[2]:.2f}")

    tags = defaultdict(int)
    for t in oos:
        tags[t["tag"]] += 1
    print(f"\nexits: {dict(tags)}")
    print(f"mean gross/trade {1e4*st.mean([t['gross'] for t in oos]):.1f}bps   "
          f"mean cost/trade {1e4*st.mean([t['cost'] for t in oos]):.1f}bps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
