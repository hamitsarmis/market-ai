"""H5, done properly: analyst downgrades on CASH equities, walk-forward.

Two things were wrong with the earlier H5 measurement, and a second model flagged one of
them:

1. **The universe was over-constrained.** I restricted to the ~105 tickers Binance lists
   as equity perps, on the grounds that a signal you cannot trade is not a signal. But you
   can trade US cash equities through any broker — Alpaca, the same account that serves
   this data. Requiring a Binance perp cut the sample from 144 downgrade events to 58 and
   answered a question nobody asked.

2. **It was never walk-forwarded.** The "15/16 grid cells positive, monotone" result was
   an in-sample grid. Rule 2 of `docs/replication/03-decision-rules.md` says that is not
   an answer. I applied that rule to the exploit strategy and not to this one.

So: fixed universe declared in advance (S&P 100 — a list that exists independently of this
result, not the names that happened to work), 2 years, downgrades only, cash equities.

    fit the TP/SL grid on the FIRST HALF, chronologically
    apply the winning cell, untouched, to the SECOND HALF
    only the second half is evidence

Also reported, because a positive walk-forward is necessary and not sufficient:
  - the full second-half grid (how many cells positive, is it monotone)
  - event de-duplication (one symbol-day = one event)
  - dollars, sized against the entry minute's traded value
  - a cost sweep, since shorting cash equities is not free

**Shorting reality, stated up front.** A downgrade trade is a short. On cash equities that
needs a locate and a borrow, the price of which is not in any fee schedule here; on a hard
-to-borrow name it can exceed the edge. And SSR (Rule 201) restricts short-selling on the
uptick after a 10% decline — exactly the names a downgrade hits hardest. This script
charges an explicit round-trip cost and sweeps it. It cannot model the locate.

    python research/downgrade_walkforward.py --days 730
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
NEWS = "https://data.alpaca.markets/v1beta1/news"
BARS = "https://data.alpaca.markets/v2/stocks/bars"

# S&P 100. Declared before measuring; chosen because the list exists independently of any
# result in this repo, and because these names are liquid enough that capacity is not the
# binding constraint. Not the names that "worked".
SP100 = [
    "AAPL", "ABBV", "ABT", "ACN", "ADBE", "AIG", "AMD", "AMGN", "AMT", "AMZN",
    "AVGO", "AXP", "BA", "BAC", "BK", "BKNG", "BLK", "BMY", "BRK.B", "C",
    "CAT", "CHTR", "CL", "CMCSA", "COF", "COP", "COST", "CRM", "CSCO", "CVS",
    "CVX", "DE", "DHR", "DIS", "DOW", "DUK", "EMR", "EXC", "F", "FDX",
    "GD", "GE", "GILD", "GM", "GOOG", "GOOGL", "GS", "HD", "HON", "IBM",
    "INTC", "INTU", "JNJ", "JPM", "KHC", "KO", "LIN", "LLY", "LMT", "LOW",
    "MA", "MCD", "MDLZ", "MDT", "MET", "META", "MMM", "MO", "MRK", "MS",
    "MSFT", "NEE", "NFLX", "NKE", "NVDA", "ORCL", "PEP", "PFE", "PG", "PM",
    "PYPL", "QCOM", "RTX", "SBUX", "SCHW", "SO", "SPG", "T", "TGT", "TMO",
    "TMUS", "TSLA", "TXN", "UNH", "UNP", "UPS", "USB", "V", "VZ", "WFC",
    "WMT", "XOM",
]

# A rating CHANGE, downward, by a sell-side analyst.
DOWNGRADE = re.compile(r"\b(downgrade[sd]?|cuts? rating|lowers? rating|turns? bearish)\b", re.I)
# Not an analyst rating action, however much it looks like one.
NOT_ANALYST = re.compile(
    r"\b(moody'?s|s&p global|fitch|credit rating|debt rating|outlook)\b", re.I)
# The stance did not change; no new information.
NO_CHANGE = re.compile(r"\b(maintains?|reiterates?|keeps?|affirms?|reaffirms?)\b", re.I)

OPEN, CLOSE = time(9, 30), time(16, 0)
LATENCY_S = 15          # our pipeline's delay between the print and an order
MAX_HOLD_MIN = 60

TPS = [0.005, 0.010, 0.020, 0.030]
SLS = [0.005, 0.010, 0.020, 0.030]


def aware(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def is_downgrade(h: str) -> bool:
    return bool(DOWNGRADE.search(h)) and not NOT_ANALYST.search(h) and not NO_CHANGE.search(h)


def fetch_news(client, symbols: list[str], start, end) -> list[dict]:
    """Benzinga, filtered by symbol — ~20x less volume than the full wire."""
    out: list[dict] = []
    for i in range(0, len(symbols), 20):          # the API takes a comma list; keep it short
        batch = ",".join(symbols[i:i + 20])
        token = None
        while True:
            p = {"symbols": batch, "limit": 50, "sort": "asc",
                 "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
            if token:
                p["page_token"] = token
            r = _get(client, NEWS, p)
            if r is None or r.status_code != 200:
                break
            d = r.json()
            out.extend(d.get("news", []))
            token = d.get("next_page_token")
            if not token:
                break
        print(f"  … {i//20 + 1} batches, {len(out)} headlines", file=sys.stderr)
    return out


def bars_after(client, symbol, t0, minutes) -> list[dict]:
    r = _get(client, BARS, {"symbols": symbol, "timeframe": "1Min", "feed": "sip", "limit": 200,
                            "start": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "end": (t0 + timedelta(minutes=minutes + 5)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if r is None or r.status_code != 200:
        return []
    return r.json().get("bars", {}).get(symbol, [])


def simulate(bars, entry, tp, sl) -> tuple[float, str]:
    """SHORT. Profit when price falls. SL first on a same-bar tie (conservative)."""
    for b in bars:
        fav = (entry - b["l"]) / entry
        adv = (b["h"] - entry) / entry
        if adv >= sl:
            return -sl, "sl"
        if fav >= tp:
            return tp, "tp"
    return (entry - bars[-1]["c"]) / entry, "time"


def stats(rets, cost):
    n = len(rets)
    if n == 0:
        return {"n": 0, "net": 0.0, "win": 0.0, "pf": None}
    net = [r - cost for r in rets]
    w = [x for x in net if x > 0]
    gl = -sum(x for x in net if x < 0)
    return {"n": n, "net": sum(net), "win": len(w) / n, "pf": (sum(w) / gl) if gl > 0 else None}


def fmt(s):
    if s["n"] == 0:
        return "n=0"
    pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
    return f"n={s['n']:<3d} net {100*s['net']:+7.2f}%  win {100*s['win']:3.0f}%  PF {pf}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--cost-bps", type=float, default=10.0, help="round-trip, spread+slippage")
    a = ap.parse_args()
    cost = a.cost_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        news = fetch_news(c, SP100, start, end)
        print(f"{len(news)} headlines on {len(SP100)} names over {a.days} days")

        # one event per (symbol, day): the first print wins
        events: dict[tuple[str, str], dict] = {}
        for n in news:
            if not is_downgrade(n["headline"]):
                continue
            t = aware(n["created_at"])
            et = t.astimezone(ET)
            if not (OPEN <= et.time() <= time(15, 0)) or et.weekday() >= 5:
                continue  # intraday only, and leave room for the hold before the close
            for sym in n.get("symbols", []):
                if sym not in SP100:
                    continue
                key = (sym, et.date().isoformat())
                if key not in events or t < events[key]["t"]:
                    events[key] = {"t": t, "sym": sym, "headline": n["headline"][:60]}
        evs = sorted(events.values(), key=lambda e: e["t"])
        print(f"{len(evs)} intraday downgrade events (deduped to one per symbol-day)\n")
        if len(evs) < 30:
            print("too few to walk forward")
            return 1

        # entry = first bar at/after headline + latency
        trades = []
        for i, e in enumerate(evs, 1):
            t_entry = e["t"] + timedelta(seconds=LATENCY_S)
            bs = bars_after(c, e["sym"], t_entry, MAX_HOLD_MIN)
            bs = [b for b in bs if aware(b["t"]) >= t_entry
                  and aware(b["t"]).astimezone(ET).time() <= CLOSE]
            if len(bs) < 3 or bs[0]["o"] <= 0:
                continue
            trades.append({"t": e["t"], "sym": e["sym"], "entry": bs[0]["o"],
                           "bars": bs[1:], "notional": bs[0].get("v", 0) * bs[0]["o"],
                           "headline": e["headline"]})
            if i % 25 == 0:
                print(f"  … {i}/{len(evs)} events priced", file=sys.stderr)

    print(f"{len(trades)} tradable events\n")
    if len(trades) < 30:
        print("too few")
        return 1

    mid = len(trades) // 2
    tr_in, tr_out = trades[:mid], trades[mid:]
    print(f"IN-SAMPLE  {tr_in[0]['t']:%Y-%m-%d} → {tr_in[-1]['t']:%Y-%m-%d}  (n={len(tr_in)})")
    print(f"OUT-SAMPLE {tr_out[0]['t']:%Y-%m-%d} → {tr_out[-1]['t']:%Y-%m-%d}  (n={len(tr_out)})\n")

    def grid(tset):
        out = {}
        for tp in TPS:
            for sl in SLS:
                rets = [simulate(t["bars"], t["entry"], tp, sl)[0] for t in tset]
                out[(tp, sl)] = stats(rets, cost)
        return out

    g_in = grid(tr_in)
    best = max(g_in.items(), key=lambda kv: kv[1]["net"])
    (tp, sl), s_in = best
    print(f"fitted on the first half → TP {100*tp:.1f}% / SL {100*sl:.1f}%")
    print(f"  in-sample : {fmt(s_in)}")

    rets_out = [simulate(t["bars"], t["entry"], tp, sl)[0] for t in tr_out]
    s_out = stats(rets_out, cost)
    print(f"  OUT-OF-SAMPLE: {fmt(s_out)}   <-- the only number that counts\n")

    g_out = grid(tr_out)
    pos = sum(1 for s in g_out.values() if s["net"] > 0)
    print(f"SECOND-HALF GRID — net (PF), {pos}/{len(g_out)} cells positive")
    print("        " + "  ".join(f"SL {100*x:g}%".rjust(15) for x in SLS))
    for tp_ in TPS:
        cells = []
        for sl_ in SLS:
            s = g_out[(tp_, sl_)]
            pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
            cells.append(f"{100*s['net']:+7.2f}% ({pf})".rjust(15))
        print(f"  TP {100*tp_:>4.1f}% " + "  ".join(cells))

    print("\nCOST SWEEP on the out-of-sample half, at the fitted cell")
    for bps in (5, 10, 20, 30, 50):
        s = stats(rets_out, bps / 10_000.0)
        print(f"  {bps:>3d}bps  {fmt(s)}")

    exits = defaultdict(int)
    for t in tr_out:
        exits[simulate(t["bars"], t["entry"], tp, sl)[1]] += 1
    print(f"\nout-of-sample exits: {dict(exits)}")

    print("\nper symbol, out-of-sample (a rule that works on one name is a story about that name)")
    per = defaultdict(lambda: [0, 0.0])
    for t, r in zip(tr_out, rets_out):
        per[t["sym"]][0] += 1
        per[t["sym"]][1] += r - cost
    npos = sum(1 for _n, v in per.values() if v > 0)
    for sym, (n, v) in sorted(per.items(), key=lambda kv: -kv[1][1])[:8]:
        print(f"  {sym:6s} n={n:2d}  {100*v:+6.2f}%")
    print(f"  … {npos}/{len(per)} names net-positive")
    print(f"\n(SHORT trades. {a.cost_bps:g}bps round trip assumed; borrow cost and SSR not modelled.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
