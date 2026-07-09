"""On the days a stock moves 5-7%, can an early-momentum rule capture 3% of it?

The ask, stated plainly: AMD moved +5% today, +6% Monday, -7% on June 16. Don't predict
those days — just catch 3% of the move once it is already underway.

That is a momentum question, not a news question. No LLM, no headline. The only thing
that must be true is: the FIRST part of the day predicts the REST of the day.

Rule under test (fixed, no fitting until the walk-forward step):
    at 10:00 ET, look at the move since the 09:30 open.
    if it is >= +THRESH  -> go long
    if it is <= -THRESH  -> go short
    exit on +TP, -SL, or the 16:00 close, whichever comes first.

Reported as always: hit rate, profit factor, the FULL grid (not the best cell), and how
much of the "edge" is one or two outlier days. Plus the null result that matters most:
whether the morning move predicts the afternoon at all (correlation + conditional hit
rate). If it doesn't, no exit rule can save it.

Data: Alpaca free tier, 1m SIP bars, regular session only.

    python research/intraday_momentum.py --symbol AMD --days 730
"""

from __future__ import annotations

import argparse
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
BARS = "https://data.alpaca.markets/v2/stocks/bars"
OPEN, ENTRY, CLOSE = time(9, 30), time(10, 0), time(16, 0)

THRESHES = [0.005, 0.010, 0.020]
TPS = [0.02, 0.03, 0.05]
SLS = [0.01, 0.015, 0.02]


def fetch_bars(client, symbol: str, start: datetime, end: datetime) -> list[dict]:
    out, token = [], None
    while True:
        p = {"symbols": symbol, "timeframe": "1Min", "feed": "sip", "limit": 10_000,
             "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
        if token:
            p["page_token"] = token
        r = _get(client, BARS, p)
        if r is None or r.status_code != 200:
            print(f"  (bars stopped: {r.status_code if r else 'retries'})", file=sys.stderr)
            return out
        d = r.json()
        out.extend(d.get("bars", {}).get(symbol, []))
        token = d.get("next_page_token")
        if not token:
            return out


def sessions(bars: list[dict]) -> dict[str, list[dict]]:
    days: dict[str, list[dict]] = defaultdict(list)
    for b in bars:
        t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
        if OPEN <= t.time() <= CLOSE and t.weekday() < 5:
            b["et"] = t
            days[t.date().isoformat()].append(b)
    return {d: sorted(v, key=lambda b: b["et"]) for d, v in days.items() if len(v) > 300}


def simulate(day: list[dict], direction: int, entry_px: float, tp: float, sl: float) -> float:
    """Walk the bars after 10:00. TP/SL at the level; SL first on a same-bar tie."""
    for b in day:
        if b["et"].time() <= ENTRY:
            continue
        fav = (b["h"] - entry_px) / entry_px if direction > 0 else (entry_px - b["l"]) / entry_px
        adv = (b["l"] - entry_px) / entry_px if direction > 0 else (entry_px - b["h"]) / entry_px
        if adv <= -sl:
            return -sl
        if fav >= tp:
            return tp
    last = day[-1]
    return direction * (last["c"] - entry_px) / entry_px


def stats(rets, fee):
    n = len(rets)
    if n == 0:
        return {"n": 0, "net": 0.0, "win": 0.0, "pf": None}
    net = [r - fee for r in rets]
    wins = [x for x in net if x > 0]
    gl = -sum(x for x in net if x < 0)
    return {"n": n, "net": sum(net), "win": len(wins) / n, "pf": (sum(wins) / gl) if gl > 0 else None}


def fmt(s):
    if s["n"] == 0:
        return "n=0"
    pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
    return f"n={s['n']:<4d} net {100*s['net']:+8.2f}%  win {100*s['win']:3.0f}%  PF {pf}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="AMD")
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--fee-bps", type=float, default=5.0)
    a = ap.parse_args()
    fee = a.fee_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        bars = fetch_bars(c, a.symbol, start, end)
    days = sessions(bars)
    print(f"{a.symbol}: {len(days)} sessions over {a.days} days\n")

    rows = []
    for _d, day in sorted(days.items()):
        o = day[0]["o"]
        at10 = next((b for b in day if b["et"].time() >= ENTRY), None)
        if not at10 or o <= 0:
            continue
        morning = (at10["o"] - o) / o
        rest = (day[-1]["c"] - at10["o"]) / at10["o"]
        full = (day[-1]["c"] - o) / o
        rows.append({"day": day, "o": o, "entry": at10["o"], "morning": morning,
                     "rest": rest, "full": full})

    # --- 0) how often does the day even move? -----------------------------
    print("HOW OFTEN DOES THE DAY MOVE (open -> close)?")
    for th in (0.03, 0.05, 0.07):
        k = sum(1 for r in rows if abs(r["full"]) >= th)
        print(f"  >= {100*th:.0f}%: {k:3d} days  ({100*k/len(rows):.0f}% of sessions, "
              f"{k/(len(rows)/21):.1f}/month)")

    # --- 1) does the morning predict the afternoon? -----------------------
    print("\nDOES THE 09:30-10:00 MOVE PREDICT THE 10:00-16:00 MOVE?")
    m = [r["morning"] for r in rows]
    rest = [r["rest"] for r in rows]
    mm, rm = st.mean(m), st.mean(rest)
    cov = sum((x - mm) * (y - rm) for x, y in zip(m, rest))
    den = (sum((x - mm) ** 2 for x in m) * sum((y - rm) ** 2 for y in rest)) ** 0.5
    corr = cov / den if den else 0.0
    same = sum(1 for r in rows if r["morning"] * r["rest"] > 0)
    print(f"  correlation(morning, rest) = {corr:+.3f}")
    print(f"  same direction: {same}/{len(rows)} ({100*same/len(rows):.0f}%)  "
          f"(50% = the morning tells you nothing)")
    for th in THRESHES:
        big = [r for r in rows if abs(r["morning"]) >= th]
        if len(big) < 10:
            continue
        cont = sum(1 for r in big if r["morning"] * r["rest"] > 0)
        print(f"  |morning| >= {100*th:.1f}%: n={len(big):3d}  continues {100*cont/len(big):3.0f}%  "
              f"mean rest (signed) {100*st.mean([(1 if r['morning']>0 else -1)*r['rest'] for r in big]):+.2f}%")

    # --- 2) the rule, full grid ------------------------------------------
    print("\nRULE: enter at 10:00 in the morning's direction, exit TP/SL/close")
    for th in THRESHES:
        picks = [r for r in rows if abs(r["morning"]) >= th]
        if len(picks) < 10:
            continue
        print(f"\n  entry threshold |morning| >= {100*th:.1f}%   ({len(picks)} trades, "
              f"{len(picks)/(len(rows)/21):.1f}/month)")
        print("        " + "  ".join(f"SL {100*s:g}%".rjust(15) for s in SLS))
        pos = 0
        for tp in TPS:
            cells = []
            for sl in SLS:
                rets = [simulate(r["day"], 1 if r["morning"] > 0 else -1, r["entry"], tp, sl)
                        for r in picks]
                s = stats(rets, fee)
                pos += s["net"] > 0
                pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
                cells.append(f"{100*s['net']:+7.2f}% ({pf})".rjust(15))
            print(f"  TP {100*tp:>3.0f}% " + "  ".join(cells))
        print(f"    -> {pos}/{len(TPS)*len(SLS)} cells net-positive")
    print(f"\n(fee {a.fee_bps:g}bps round-trip; TP/SL fill at the level; SL first on a tie)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
