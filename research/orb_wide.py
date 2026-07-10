"""Confirmation test: does the narrow-opening-range filter survive on 200 names?

One filter out of twenty survived the walk-forward on the S&P 100 without collapsing:

    OR width / ATR(14) <= 0.15   ->  in-sample +0.347R, out-of-sample +0.299R (n=177, t=1.52)

t=1.52 is not significance. But the effect barely decayed out-of-sample, and n was tiny
because the cut keeps ~2% of trades. If the effect is real, n is the only thing missing:
t grows with sqrt(n), so 5x the symbols should push t past 3 if the mean holds.

Two disciplines, because this is a confirmation and not a search:

  THE THRESHOLD IS FROZEN. 0.15 was chosen on the S&P 100. It is not re-tuned here.
  Re-optimising it on the new data would just be a second round of fitting, and the
  first round is exactly what this test is supposed to check.

  THE UNIVERSE IS RANKED AT THE START, NOT THE END. Taking "the 200 most liquid names
  today" selects the companies that did well over the sample — survivorship, wearing a
  liquidity costume. Instead, dollar volume is measured in the FIRST month of the window
  (2024-07) and the ranking is fixed there. A name that collapsed afterwards stays in.

The strategy is unchanged from `orb_replication.py` (Zarattini/Barbon/Aziz rules, verbatim).
The only new thing is the filter and a much larger sample.

Reported: the frozen filter on the new symbols (the real test), the unfiltered baseline
for reference, the filter's behaviour across OR-width deciles (a real effect should be
monotone, not a cliff at 0.15), and per-symbol counts.

    python research/orb_wide.py --symbols 200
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
from orb_replication import daily_stats, sessions, simulate  # noqa: E402
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

# The live trading host rejects data-plan keys (401); the paper host serves the same
# asset list and needs no live-trading entitlement.
ASSETS = "https://paper-api.alpaca.markets/v2/assets"
BARS = "https://data.alpaca.markets/v2/stocks/bars"
CACHE = os.path.join(os.path.dirname(__file__), ".cache_orb_universe.json")

OR_WIDTH_CUT = 0.15        # FROZEN. Chosen on the S&P 100. Not re-tuned.
RANK_DAYS = 21             # the first month of the window; ranking is fixed there


def liquid_universe(client, start: datetime, n: int) -> list[str]:
    """Rank by dollar volume in the FIRST month of the sample, never the last."""
    if os.path.exists(CACHE):
        cached = json.load(open(CACHE))
        if cached.get("n") >= n and cached.get("start") == start.strftime("%Y-%m-%d"):
            return cached["symbols"][:n]

    r = _get(client, ASSETS, {"status": "active", "asset_class": "us_equity"})
    if r is None or r.status_code != 200:
        print("assets fetch failed", file=sys.stderr)
        return []
    syms = sorted({a["symbol"] for a in r.json()
                   if a.get("tradable") and a.get("exchange") in ("NYSE", "NASDAQ")
                   and "." not in a["symbol"] and len(a["symbol"]) <= 5})
    print(f"  {len(syms)} tradable US equities; ranking by dollar volume "
          f"{start:%Y-%m-%d} + {RANK_DAYS}d", file=sys.stderr)

    dv: dict[str, float] = {}
    end = start + timedelta(days=RANK_DAYS * 2)
    for i in range(0, len(syms), 100):          # the bars endpoint takes a symbol list
        batch = ",".join(syms[i:i + 100])
        token = None
        rows: dict[str, list] = defaultdict(list)
        while True:
            p = {"symbols": batch, "timeframe": "1Day", "feed": "sip", "limit": 10000,
                 "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
            if token:
                p["page_token"] = token
            rr = _get(client, BARS, p)
            if rr is None or rr.status_code != 200:
                break
            d = rr.json()
            for s, bars in (d.get("bars") or {}).items():
                rows[s].extend(bars)
            token = d.get("next_page_token")
            if not token:
                break
        for s, bars in rows.items():
            vals = [b["c"] * b["v"] for b in bars if b.get("v") and b["c"] > 5]
            if len(vals) >= 10:
                dv[s] = st.median(vals)
        print(f"    … {i+100}/{len(syms)} screened, {len(dv)} with data", file=sys.stderr)

    ranked = [s for s, _v in sorted(dv.items(), key=lambda kv: -kv[1])]
    json.dump({"n": len(ranked), "start": start.strftime("%Y-%m-%d"), "symbols": ranked},
              open(CACHE, "w"))
    return ranked[:n]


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
        return f"  {lbl:34s} n<2"
    return (f"  {lbl:34s} n={s['n']:<6d} totR {s['sum']:+9.1f}  meanR {s['mean']:+.3f}  "
            f"win {100*s['win']:3.0f}%  t={s['t']:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--symbols", type=int, default=200)
    a = ap.parse_args()

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        universe = liquid_universe(c, start, a.symbols)
        if len(universe) < 50:
            print("universe too small")
            return 1
        print(f"universe: {len(universe)} names, ranked on {start:%Y-%m} liquidity\n"
              f"  top 10: {universe[:10]}\n", file=sys.stderr)

        trades = []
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
                atr = day["atr"]
                tr.update(sym=sym, date=d,
                          or_width=(day["or_h"] - day["or_l"]) / atr if atr else None)
                trades.append(tr)
            if k % 20 == 0:
                print(f"  … {k}/{len(universe)} symbols, {len(trades)} trades",
                      file=sys.stderr)

    if len(trades) < 500:
        print(f"only {len(trades)} trades")
        return 1
    trades.sort(key=lambda t: t["date"])
    ok = [t for t in trades if t["or_width"] is not None]

    print("=" * 82)
    print(f"{len(trades)} ORB trades across {len({t['sym'] for t in trades})} names, "
          f"{trades[0]['date']} → {trades[-1]['date']}")
    print(f"filter FROZEN at OR width / ATR <= {OR_WIDTH_CUT} (chosen on the S&P 100)\n")

    print(show("unfiltered baseline", agg([t["R_net"] for t in trades])))
    narrow = [t for t in ok if t["or_width"] <= OR_WIDTH_CUT]
    wide = [t for t in ok if t["or_width"] > OR_WIDTH_CUT]
    print(show(f"NARROW OR (<= {OR_WIDTH_CUT})", agg([t["R_net"] for t in narrow])))
    print(show(f"wide OR (> {OR_WIDTH_CUT})", agg([t["R_net"] for t in wide])))
    print(f"\n  the cut keeps {100*len(narrow)/len(ok):.1f}% of trades")

    sn = agg([t["R_net"] for t in narrow])
    if sn:
        print(f"  narrow-OR t = {sn['t']:+.2f}  vs  1.96 (raw)  and 3.02 (Bonferroni for the "
              f"20 cuts originally tried)")
        verdict = ("CONFIRMED at the adjusted threshold" if abs(sn["t"]) > 3.02
                   else "significant only at the raw threshold — treat with suspicion"
                   if abs(sn["t"]) > 1.96 else "NOT distinguishable from zero")
        print(f"  → {verdict}")

    print("\nBY OR-WIDTH DECILE (a real effect is monotone; a cliff at 0.15 is a fitted cut)")
    ok.sort(key=lambda t: t["or_width"])
    q = max(len(ok) // 10, 1)
    for i in range(10):
        part = ok[i * q:(i + 1) * q] if i < 9 else ok[9 * q:]
        s = agg([t["R_net"] for t in part])
        if not s:
            continue
        med = st.median([t["or_width"] for t in part])
        bar = "#" * max(0, min(30, int(30 * (s["mean"] + 0.3) / 0.9)))
        print(f"  d{i+1:<2d} medOR/ATR {med:5.3f}  n={s['n']:<5d} meanR {s['mean']:+.3f} "
              f"t={s['t']:+5.2f}  {bar}")

    print("\nWALK-FORWARD on the narrow-OR subset (chronological halves)")
    mid = len(narrow) // 2
    print(show("first half", agg([t["R_net"] for t in narrow[:mid]])))
    print(show("second half", agg([t["R_net"] for t in narrow[mid:]])))

    per = defaultdict(float)
    for t in narrow:
        per[t["sym"]] += t["R_net"]
    pos = sum(1 for v in per.values() if v > 0)
    print(f"\n  {pos}/{len(per)} names net-positive on the narrow-OR subset; "
          f"median symbol {st.median(list(per.values())):+.2f}R")
    srt = sorted([t["R_net"] for t in narrow], reverse=True)
    tot = sum(srt)
    if tot:
        print(f"  best 10 trades = {100*sum(srt[:10])/tot:.0f}% of the subset's total")
    return 0


if __name__ == "__main__":
    sys.exit(main())
