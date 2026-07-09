"""Trade the MOVE, not the sign: a breakout straddle around macro releases.

Every hypothesis in this project died on the same wall — direction. Moves are plentiful;
the sign is a coin flip. This test walks around the wall instead of into it.

On a CPI / FOMC / NFP release the ONE thing known in advance is that volatility will
spike. So: before the print, arm two stop orders around the price. Whichever side the
market breaks, ride it; cancel the other (OCO). No forecast, no model, no LLM.

    reference P   = close of the minute before the release
    long  trigger = P * (1 + buffer)
    short trigger = P * (1 - buffer)
    exit          = TP / SL / time cap

Where this usually dies, and how it is modelled honestly:

  WHIPSAW. The release minute's bar spans a huge range and often touches BOTH triggers.
  With 1m bars we cannot know which came first. Assuming the winner is a lie that makes
  every straddle backtest look profitable. So when a bar hits both, we assume we were
  filled on the side that the bar then closed AGAINST — the adverse case.

  FILLS. Stop orders are modelled as filling exactly at the trigger. Real stops slip,
  worst precisely in the release second. So these numbers are an UPPER bound. The
  --slip-bps sweep shows how fast that upper bound collapses.

Instruments: SPY and QQQ. Binance lists perps for both, so this is tradable 24/7 — the
release lands at 08:30 ET, an hour before the cash market opens.

    python research/straddle_release.py --days 730
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
NEWS = "https://data.alpaca.markets/v1beta1/news"
BARS = "https://data.alpaca.markets/v2/stocks/bars"
CACHE = os.path.join(os.path.dirname(__file__), ".cache_macro_releases.json")

EVENTS = {
    "CPI": re.compile(r"\b(cpi|consumer price index|inflation rate)\b", re.I),
    "FOMC": re.compile(r"\b(fomc|fed (holds|cuts|raises|keeps)|federal reserve (holds|cuts|raises)|"
                       r"rate decision|interest rate decision)\b", re.I),
    "NFP": re.compile(r"\b(nonfarm|non-farm|jobs report|payrolls|unemployment rate)\b", re.I),
}
# Index ETFs move ~0.15% on a macro print — below the 0.14% round-trip cost, so the
# straddle cannot win there no matter how the exits are tuned. The only lever is the
# instrument: TQQQ/SQQQ are 3x, UVXY is vol itself. Cost is a fixed % of notional, so
# tripling the move triples the move/cost ratio. All three have Binance perps.
SYMBOLS = ["TQQQ", "SQQQ", "UVXY"]
BUFFERS = [0.0015, 0.0030, 0.0060]     # how far from P the triggers sit
TPS = [0.005, 0.010, 0.020]
SLS = [0.003, 0.005, 0.010]
HOLD_MIN = 60


def scan_releases(client, start, end) -> dict[str, str]:
    """Only the windows a macro number can print in. Cached — the wire does not change."""
    if os.path.exists(CACHE):
        return json.load(open(CACHE))
    found: dict[str, str] = {}
    day = start.astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0)
    n = 0
    while day <= end.astimezone(ET):
        if day.weekday() < 5:
            for h0, m0, h1, m1 in ((8, 25, 8, 50), (14, 0, 14, 20)):
                a = day.replace(hour=h0, minute=m0).astimezone(timezone.utc)
                b = day.replace(hour=h1, minute=m1).astimezone(timezone.utc)
                if b > end:
                    continue
                r = _get(client, NEWS, {"start": a.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        "end": b.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        "limit": 50, "sort": "asc"})
                if r is None or r.status_code != 200:
                    continue
                for item in r.json().get("news", []):
                    for name, rx in EVENTS.items():
                        if rx.search(item["headline"]):
                            key = f"{name}|{day.date().isoformat()}"
                            if key not in found or item["created_at"] < found[key]:
                                found[key] = item["created_at"]
            n += 1
            if n % 100 == 0:
                print(f"  … {n} days, {len(found)} releases", file=sys.stderr)
        day += timedelta(days=1)
    json.dump(found, open(CACHE, "w"))
    return found


def bars(client, symbol, t0, minutes) -> list[dict]:
    r = _get(client, BARS, {"symbols": symbol, "timeframe": "1Min", "feed": "sip", "limit": 300,
                            "start": (t0 - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "end": (t0 + timedelta(minutes=minutes + 2)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if r is None or r.status_code != 200:
        return []
    return r.json().get("bars", {}).get(symbol, [])


def straddle(bs: list[dict], t0: datetime, buf: float, tp: float, sl: float, slip: float,
             whipsaw: str = "adverse"):
    """Returns (ret, tag).

    `whipsaw` decides what to assume when ONE 1m bar touches both triggers — the intrabar
    order is unknowable at this resolution:
      "adverse"     -> we were filled on the side the bar closed against (worst case)
      "optimistic"  -> filled on the side it closed toward (best case)
      "skip"        -> exclude the event entirely (no assumption; smaller, clean sample)
    Reporting only "adverse" rigs the answer: at a 0.05% buffer nearly every release
    touches both, so every trade becomes a forced loser. The truth lies between the
    bounds, and if they disagree the honest answer is "1m bars cannot decide this".
    """
    pre = [b for b in bs if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) < t0]
    post = [b for b in bs if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) >= t0][:HOLD_MIN]
    if not pre or len(post) < 3:
        return None
    p = pre[-1]["c"]
    up, dn = p * (1 + buf), p * (1 - buf)

    entry = direction = None
    for i, b in enumerate(post):
        hit_up, hit_dn = b["h"] >= up, b["l"] <= dn
        if hit_up and hit_dn:
            if whipsaw == "skip":
                return None
            toward = 1 if b["c"] >= p else -1
            direction = toward if whipsaw == "optimistic" else -toward
            entry = up if direction > 0 else dn
        elif hit_up:
            direction, entry = 1, up
        elif hit_dn:
            direction, entry = -1, dn
        if entry is not None:
            rest = post[i:]
            break
    if entry is None:
        return 0.0, "no_trigger"

    entry *= (1 + direction * slip)  # stops slip against you
    for b in rest:
        fav = (b["h"] - entry) / entry if direction > 0 else (entry - b["l"]) / entry
        adv = (b["l"] - entry) / entry if direction > 0 else (entry - b["h"]) / entry
        if adv <= -sl:
            return -sl - slip, "sl"
        if fav >= tp:
            return tp - slip, "tp"
    last = rest[-1]["c"]
    return direction * (last - entry) / entry - slip, "time"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--fee-bps", type=float, default=10.0)
    ap.add_argument("--slip-bps", type=float, default=2.0)
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    a = ap.parse_args()
    fee, slip = a.fee_bps / 10_000.0, a.slip_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        cache_all: dict = {}
        rel = scan_releases(c, start, end)
        counts: dict[str, int] = defaultdict(int)
        for k in rel:
            counts[k.split("|")[0]] += 1
        print(f"{len(rel)} releases: {dict(counts)}  (cache: {CACHE})\n")

        for sym in a.symbols.split(","):
          for mode in ("adverse", "optimistic", "skip"):
            print(f"=== {sym} — breakout straddle, no direction forecast "
                  f"[whipsaw={mode}] ===")
            print(f"  entry = stop orders at +-buffer from the pre-release close; "
                  f"fee {a.fee_bps:g}bps, slip {a.slip_bps:g}bps/leg")
            cache_bars = cache_all.setdefault(sym, {})
            for buf in BUFFERS:
                print(f"\n  buffer {100*buf:.2f}%")
                print("        " + "  ".join(f"SL {100*s:g}%".rjust(15) for s in SLS))
                pos = 0
                for tp in TPS:
                    cells = []
                    for sl in SLS:
                        rets, tags = [], defaultdict(int)
                        for key, ts in sorted(rel.items(), key=lambda kv: kv[1]):
                            t0 = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                            if key not in cache_bars:
                                cache_bars[key] = bars(c, sym, t0, HOLD_MIN)
                            bs = cache_bars[key]
                            if len(bs) < 5:
                                continue
                            out = straddle(bs, t0, buf, tp, sl, slip, whipsaw=mode)
                            if out is None:
                                continue
                            r, tag = out
                            tags[tag] += 1
                            if tag != "no_trigger":
                                rets.append(r - fee)
                        if len(rets) < 10:
                            cells.append("n<10".rjust(15))
                            continue
                        w = [x for x in rets if x > 0]
                        gl = -sum(x for x in rets if x < 0)
                        pf = (sum(w) / gl) if gl > 0 else float("inf")
                        pos += sum(rets) > 0
                        cells.append(f"{100*sum(rets):+7.2f}% ({pf:.2f})".rjust(15))
                    print(f"  TP {100*tp:>4.1f}% " + "  ".join(cells))
                print(f"    -> {pos}/{len(TPS)*len(SLS)} cells positive   "
                      f"(triggered {sum(v for k,v in tags.items() if k!='no_trigger')}/"
                      f"{sum(tags.values())})")
            print()
    print("(whipsaw modelled adversely: when one bar hits both triggers we assume the losing side)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
