"""Earnings surprises: the one hypothesis where direction is READ, not predicted.

Everything measured in this repo died on the same wall — direction. Moves are plentiful;
the sign is a coin flip (crypto news 51%, Trump 53%, morning momentum 49%, macro's first
minute 48%, volume spikes 49%). The one survivor, analyst downgrades, is different in kind:
the headline IS the event, not a report of one. But it is thin (+2.6%/yr, t=0.76).

Earnings share that property and improve on it in every dimension:

    "NVIDIA Q4 Adj. EPS $1.62 Beats $1.53 Estimate, Sales $68.127B Beat $66.003B Est"
     21:32:40Z = 16:32 ET, thirty-two minutes after the cash market shut.

  - The direction is stated arithmetically. Beat -> long. Miss -> short. No model.
  - The move is 5-10%, not the 0.1% of a news headline.
  - The timing is on a calendar.
  - It prints when the cash market is CLOSED. Binance's equity perps trade 24/7, so the
    position can be taken in a window most participants cannot act in. That is the first
    structural asymmetry this project has found.

The obvious objection — HFT prices it in milliseconds, and this pipeline is ~15s late —
was tested on macro releases and did not hold: the 29 minutes after a print carry 3.3x the
move of the print minute itself. This measures whether the same is true here.

Three questions, in order of how much they can kill the idea:

  Q1  Is the move over before we can act? Compare the first minute after the print with
      the next 30. If the first minute has it all, stop here.
  Q2  Does the SIGN of the surprise predict the sign of the move? beat -> up, miss -> down.
      This is the whole thesis. If it is a coin flip, the arithmetic is already priced.
  Q3  Does the SIZE of the surprise matter? A 20% beat should move more than a 1% beat.
      If it does not, we are looking at noise that happens to correlate with a label.

Prices come from the CASH tape (Alpaca SIP bars cover extended hours), because the equity
perps have only existed since May 2026. The perp is where this would execute; a separate
run has already measured cash/perp correlation at 0.95 in the pre-market window.

    python research/earnings_surprise.py --days 730
"""

from __future__ import annotations

import argparse
import os
import re
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100, aware, fetch_news  # noqa: E402
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
BARS = "https://data.alpaca.markets/v2/stocks/bars"

# "Q4 Adj. EPS $1.62 Beats $1.53 Estimate" / "EPS $0.44 Misses $0.51 Estimate"
EPS = re.compile(
    r"EPS\s+\$?(-?[\d.]+)\s+(Beats?|Misses)\s+\$?(-?[\d.]+)\s+(?:Estimate|Est)", re.I)
# guard: "Sales $68.127B Beat $66.003B Est" is a second surprise in the same headline;
# we key on the EPS one and read sales separately if present.
SALES = re.compile(r"Sales\s+\$?([\d.]+)([BM])\s+(Beat|Miss)", re.I)

FWD = [1, 5, 15, 30, 60]          # minutes after the print


def surprise(headline: str):
    """(direction, relative EPS surprise) or None. direction: +1 beat, -1 miss."""
    m = EPS.search(headline)
    if not m:
        return None
    actual, verb, est = float(m.group(1)), m.group(2).lower(), float(m.group(3))
    if est == 0:
        return None
    d = 1 if verb.startswith("beat") else -1
    # sanity: the verb must agree with the arithmetic, else the headline is malformed
    if (actual > est) != (d > 0):
        return None
    return d, (actual - est) / abs(est)


def bars_around(client, symbol, t0, minutes):
    r = _get(client, BARS, {"symbols": symbol, "timeframe": "1Min", "feed": "sip",
                            "limit": 400,
                            "start": (t0 - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "end": (t0 + timedelta(minutes=minutes + 5)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if r is None or r.status_code != 200:
        return []
    return r.json().get("bars", {}).get(symbol, [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--symbols", type=int, default=102)
    a = ap.parse_args()

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)
    universe = SP100[: a.symbols]

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        news = fetch_news(c, universe, start, end)
        print(f"{len(news)} headlines")

        events = {}
        for n in news:
            s = surprise(n["headline"])
            if not s:
                continue
            t = aware(n["created_at"])
            for sym in n.get("symbols", []):
                if sym not in universe:
                    continue
                k = (sym, t.date().isoformat())
                if k not in events or t < events[k]["t"]:
                    events[k] = {"t": t, "sym": sym, "dir": s[0], "surp": s[1],
                                 "h": n["headline"][:64]}
        evs = sorted(events.values(), key=lambda e: e["t"])
        beats = sum(1 for e in evs if e["dir"] > 0)
        print(f"{len(evs)} EPS-surprise prints  ({beats} beats, {len(evs)-beats} misses)\n")
        if len(evs) < 30:
            print("too few — check the regex against the wire's phrasing")
            return 1

        rows = []
        for i, e in enumerate(evs, 1):
            bs = bars_around(c, e["sym"], e["t"], max(FWD))
            post = [b for b in bs if aware(b["t"]) >= e["t"]]
            pre = [b for b in bs if aware(b["t"]) < e["t"]]
            if len(post) < 2 or not pre or pre[-1]["c"] <= 0:
                continue
            p0 = pre[-1]["c"]                        # last price before the print
            r = {"e": e, "p0": p0, "first": (post[0]["c"] - post[0]["o"]) / post[0]["o"]}
            for k in FWD:
                if len(post) > k:
                    r[k] = (post[k]["c"] - p0) / p0   # from the pre-print price
            # what a 15s-late system could still get: enter at the close of minute 1
            if len(post) > 1 and post[0]["c"] > 0:
                r["late_entry"] = post[0]["c"]
                for k in FWD[1:]:
                    if len(post) > k:
                        r[f"late{k}"] = (post[k]["c"] - post[0]["c"]) / post[0]["c"]
            rows.append(r)
            if i % 25 == 0:
                print(f"  … {i}/{len(evs)} priced", file=sys.stderr)

    print(f"{len(rows)} events with an extended-hours price path\n")
    if len(rows) < 30:
        print("too few priced")
        return 1

    # ---------- Q1: is the move over in the first minute? ----------
    print("Q1  IS THE MOVE OVER BEFORE WE CAN ACT?")
    m1 = [abs(r["first"]) for r in rows if "first" in r]
    for k in (15, 30, 60):
        rest = [abs(r[f"late{k}"]) for r in rows if f"late{k}" in r]
        if len(rest) < 20:
            continue
        print(f"  minute 1: mean |move| {100*st.mean(m1):.3f}%   "
              f"minutes 2-{k+1}: {100*st.mean(rest):.3f}%   "
              f"ratio {st.mean(rest)/st.mean(m1):.2f}x")

    # ---------- Q2: does the sign of the surprise predict the sign of the move? ----------
    print("\nQ2  DOES beat/miss PREDICT THE DIRECTION?  (this is the whole thesis)")
    print(f"  {'horizon':>10s} {'n':>5s} {'hit rate':>9s} {'mean signed':>13s} {'mean |move|':>12s}")
    for k in FWD:
        sub = [r for r in rows if k in r]
        if len(sub) < 20:
            continue
        signed = [r["e"]["dir"] * r[k] for r in sub]
        hit = sum(1 for x in signed if x > 0)
        print(f"  {str(k)+'m':>10s} {len(sub):>5d} {100*hit/len(sub):>8.0f}% "
              f"{100*st.mean(signed):>+12.3f}% {100*st.mean([abs(r[k]) for r in sub]):>11.3f}%")

    print("\n  same, but entering LATE (at the close of minute 1 — what we could reach):")
    for k in FWD[1:]:
        sub = [r for r in rows if f"late{k}" in r]
        if len(sub) < 20:
            continue
        signed = [r["e"]["dir"] * r[f"late{k}"] for r in sub]
        hit = sum(1 for x in signed if x > 0)
        print(f"  {str(k)+'m':>10s} {len(sub):>5d} {100*hit/len(sub):>8.0f}% "
              f"{100*st.mean(signed):>+12.3f}% {100*st.mean([abs(r[f'late{k}']) for r in sub]):>11.3f}%")

    # ---------- Q3: does the SIZE of the surprise matter? ----------
    print("\nQ3  DOES THE SIZE OF THE SURPRISE MATTER?  (monotone => causal, flat => label noise)")
    sub = [r for r in rows if 30 in r]
    sub.sort(key=lambda r: abs(r["e"]["surp"]))
    q = len(sub) // 4
    for i, name in enumerate(["smallest 25%", "25-50%", "50-75%", "largest 25%"]):
        part = sub[i*q:(i+1)*q] if i < 3 else sub[3*q:]
        if not part:
            continue
        signed = [r["e"]["dir"] * r[30] for r in part]
        hit = sum(1 for x in signed if x > 0)
        med = st.median([abs(r["e"]["surp"]) for r in part])
        print(f"  {name:14s} n={len(part):<4d} median surprise {100*med:>6.1f}%   "
              f"30m hit {100*hit/len(part):>3.0f}%   mean signed {100*st.mean(signed):>+7.3f}%")

    # beats vs misses separately — they are not symmetric in real markets
    print("\n  beats and misses, separately at 30m:")
    for d, lbl in ((1, "beats"), (-1, "misses")):
        part = [r for r in rows if 30 in r and r["e"]["dir"] == d]
        if len(part) < 15:
            continue
        signed = [d * r[30] for r in part]
        hit = sum(1 for x in signed if x > 0)
        print(f"    {lbl:7s} n={len(part):<4d} hit {100*hit/len(part):>3.0f}%   "
              f"mean signed {100*st.mean(signed):>+7.3f}%   "
              f"mean |move| {100*st.mean([abs(r[30]) for r in part]):.2f}%")

    print("\n(prices from the cash tape's extended hours; the perp is the execution venue,")
    print(" and cash/perp pre-market correlation was measured at 0.95 separately)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
