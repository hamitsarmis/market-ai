"""Resolve the straddle with TICK data — no intrabar assumption left.

`straddle_release.py` on UVXY split three ways depending on what we assumed about the
32 releases whose entry bar touched BOTH triggers:

    92 unambiguous events  : +15.05%, PF 1.53
    all 124, adverse guess : PF 0.62-1.00
    all 124, "skip" the 32 : 9/9 cells positive  <- not a strategy, just easy-mode

The whole answer lives in those 32. A 1m bar cannot say which trigger printed first.
Alpaca's free tier serves nanosecond trades, so it can — exactly.

This walks the actual trade prints after each release, finds the FIRST trade that crosses
either trigger, enters there, then continues on 1m bars for the exit. Nothing is assumed:
if the market whipsawed down-then-up, we are short at the low and get stopped, and that
loss is counted.

Also reports, for the ambiguous events specifically, which side really came first — the
number that decides whether the strategy is real.

    python research/straddle_tick.py --symbol UVXY
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from stocks_feasibility import _get, _headers, _keys  # noqa: E402
from straddle_release import BARS, CACHE, HOLD_MIN, bars  # noqa: E402

TRADES = "https://data.alpaca.markets/v2/stocks/trades"
BUFFERS = [0.0015, 0.0030]
TPS = [0.005, 0.010, 0.020]
SLS = [0.003, 0.005, 0.010]


def fetch_trades(client, symbol, t0, seconds) -> list[dict]:
    """Every print in the [t0, t0+seconds] window, in time order."""
    out, token = [], None
    end = t0 + timedelta(seconds=seconds)
    while True:
        p = {"symbols": symbol, "feed": "sip", "limit": 10_000,
             "start": t0.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
             "end": end.strftime("%Y-%m-%dT%H:%M:%S.%fZ")}
        if token:
            p["page_token"] = token
        r = _get(client, TRADES, p)
        if r is None or r.status_code != 200:
            return out
        d = r.json()
        out.extend(d.get("trades", {}).get(symbol, []))
        token = d.get("next_page_token")
        if not token or len(out) > 200_000:
            return out


def first_cross(trades: list[dict], up: float, dn: float):
    """The first print that crosses either trigger: (direction, fill, timestamp).
    No assumption — this is the actual tape."""
    for t in trades:
        p = t["p"]
        if p >= up or p <= dn:
            ts = datetime.fromisoformat(t["t"].replace("Z", "+00:00"))
            return (1, up, ts) if p >= up else (-1, dn, ts)
    return None


def exit_from_bars(bs, entry_t, direction, entry, tp, sl, slip):
    """Bars strictly AFTER the minute we entered in.

    The bar containing the entry tick also contains the price action BEFORE we were
    filled — letting its high/low fire a TP/SL would stop us out on a move that preceded
    the entry. (The same reverse-lookahead bug bit strategy_exit.py; fixed there too.)"""
    entry_min = entry_t.replace(second=0, microsecond=0)
    for b in bs:
        bt = datetime.fromisoformat(b["t"].replace("Z", "+00:00"))
        if bt <= entry_min:
            continue
        fav = (b["h"] - entry) / entry if direction > 0 else (entry - b["l"]) / entry
        adv = (b["l"] - entry) / entry if direction > 0 else (entry - b["h"]) / entry
        if adv <= -sl:
            return -sl - slip, "sl"
        if fav >= tp:
            return tp - slip, "tp"
    last = bs[-1]["c"] if bs else entry
    return direction * (last - entry) / entry - slip, "time"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="UVXY")
    ap.add_argument("--fee-bps", type=float, default=10.0)
    ap.add_argument("--slip-bps", type=float, default=2.0)
    ap.add_argument("--tick-seconds", type=int, default=120)
    a = ap.parse_args()
    fee, slip = a.fee_bps / 10_000.0, a.slip_bps / 10_000.0
    sym = a.symbol

    rel = json.load(open(CACHE))
    print(f"{len(rel)} releases; resolving {sym} with tick prints "
          f"(first {a.tick_seconds}s after each)\n")

    kid, ksec = _keys()
    events = []
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        for i, (key, ts) in enumerate(sorted(rel.items(), key=lambda kv: kv[1]), 1):
            t0 = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            bs = bars(c, sym, t0, HOLD_MIN)
            pre = [b for b in bs if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) < t0]
            post = [b for b in bs if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) >= t0]
            if not pre or len(post) < 3:
                continue
            p = pre[-1]["c"]
            tr = fetch_trades(c, sym, t0, a.tick_seconds)
            if len(tr) < 5:
                continue
            first = post[0]
            events.append({"key": key, "t0": t0, "p": p, "bars": post, "trades": tr,
                           "both_in_bar": None, "hi": first["h"], "lo": first["l"]})
            if i % 25 == 0:
                print(f"  … {i}/{len(rel)} releases, {len(events)} usable", file=sys.stderr)

    print(f"{len(events)} releases with tick data\n")
    if len(events) < 30:
        print("too few")
        return 1

    for buf in BUFFERS:
        # classify: was the entry bar ambiguous?
        amb = clean = 0
        first_side = defaultdict(int)
        for e in events:
            up, dn = e["p"] * (1 + buf), e["p"] * (1 - buf)
            both = e["hi"] >= up and e["lo"] <= dn
            e["both_in_bar"] = both
            amb += both
            clean += not both
            fc = first_cross(e["trades"], up, dn)
            e["cross"] = fc
            if both and fc:
                first_side["up" if fc[0] > 0 else "dn"] += 1

        print(f"buffer {100*buf:.2f}%  —  {clean} unambiguous, {amb} ambiguous "
              f"(1m bar hit both)")
        if amb:
            print(f"  tick says, on the ambiguous ones: first cross UP {first_side['up']}, "
                  f"DOWN {first_side['dn']}")
        print("        " + "  ".join(f"SL {100*s:g}%".rjust(17) for s in SLS))
        pos = 0
        for tp in TPS:
            cells = []
            for sl in SLS:
                rets, amb_rets = [], []
                for e in events:
                    if not e["cross"]:
                        continue
                    direction, entry, entry_t = e["cross"]
                    entry *= (1 + direction * slip)
                    r, _tag = exit_from_bars(e["bars"], entry_t, direction, entry, tp, sl, slip)
                    net = r - fee
                    rets.append(net)
                    if e["both_in_bar"]:
                        amb_rets.append(net)
                if len(rets) < 20:
                    cells.append("n<20".rjust(17))
                    continue
                w = [x for x in rets if x > 0]
                gl = -sum(x for x in rets if x < 0)
                pf = (sum(w) / gl) if gl > 0 else float("inf")
                pos += sum(rets) > 0
                cells.append(f"{100*sum(rets):+7.2f}% ({pf:.2f})".rjust(17))
            print(f"  TP {100*tp:>4.1f}% " + "  ".join(cells))
        print(f"    -> {pos}/{len(TPS)*len(SLS)} cells positive  (TICK-RESOLVED, no assumption)")

        # what did the ambiguous ones actually cost?
        tp0, sl0 = 0.020, 0.005
        a_rets, c_rets = [], []
        for e in events:
            if not e["cross"]:
                continue
            direction, entry, entry_t = e["cross"]
            entry *= (1 + direction * slip)
            r, _ = exit_from_bars(e["bars"], entry_t, direction, entry, tp0, sl0, slip)
            (a_rets if e["both_in_bar"] else c_rets).append(r - fee)
        if a_rets and c_rets:
            print(f"    at TP2%/SL0.5%:  unambiguous {100*sum(c_rets):+.2f}% (n={len(c_rets)})   "
                  f"ambiguous {100*sum(a_rets):+.2f}% (n={len(a_rets)})")
        print()

    print("(entry = first tick to cross a trigger; exits on 1m bars; fee+slip charged)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
