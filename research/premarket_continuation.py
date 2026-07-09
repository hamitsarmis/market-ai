"""Does the EARLY pre-market move predict the rest of the day?

This is the one idea in this project that has a structural reason to work, and it is the
user's: Binance lists equity perps that trade 24/7 with real depth (AMDUSDT did $11.7M in
pre-market hours). So you can be positioned before the US cash market opens, in a window
where most participants cannot act.

That capability is only worth something if the early move CONTINUES. Test:

    look at the move from 04:00 to 07:00 ET (early pre-market)
    if |move| >= THRESH, enter at 07:00 in that direction
    exit at the 16:00 close (or TP/SL)

If the 04:00-07:00 move is informative, the 07:00->16:00 return should follow it more
often than a coin flip. If not, the perp lets you enter early into noise, which is worse
than not being able to enter at all.

Crucially this is measured on the CASH tape (Alpaca SIP, extended hours included), not on
the perp, because the perp only has ~2 months of history. The perp is the execution venue;
the cash tape is the signal. Their pre-market moves tracked each other today (+1.95% vs
+2.03%), so this is a reasonable proxy — stated, not assumed.

No LLM, no news. Just: does early pre-market predict the day?

    python research/premarket_continuation.py --days 365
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
from intraday_momentum import fetch_bars, stats  # noqa: E402
from stocks_feasibility import _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
EARLY_START, EARLY_END = time(4, 0), time(7, 0)   # the window the perp lets us trade
OPEN, CLOSE = time(9, 30), time(16, 0)

SYMBOLS = ["AMD", "NVDA", "TSLA", "AAPL", "MSFT", "META", "GOOGL", "AMZN", "INTC",
           "MU", "AVGO", "QCOM", "CRM", "NFLX", "MRVL", "SMCI", "COIN", "PLTR"]
THRESHES = [0.005, 0.010, 0.020]
TPS = [0.02, 0.03]
SLS = [0.01, 0.015]


def by_day(bars: list[dict]) -> dict[str, list[dict]]:
    days: dict[str, list[dict]] = defaultdict(list)
    for b in bars:
        t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
        if t.weekday() >= 5:
            continue
        b["et"] = t
        days[t.date().isoformat()].append(b)
    return {d: sorted(v, key=lambda x: x["et"]) for d, v in days.items()}


def at_or_after(day, tt):
    return next((b for b in day if b["et"].time() >= tt), None)


def simulate(day, direction, entry_px, tp, sl) -> float:
    """From 07:00 ET to the close; TP/SL at the level, SL first on a tie."""
    for b in day:
        if b["et"].time() < EARLY_END:
            continue
        fav = (b["h"] - entry_px) / entry_px if direction > 0 else (entry_px - b["l"]) / entry_px
        adv = (b["l"] - entry_px) / entry_px if direction > 0 else (entry_px - b["h"]) / entry_px
        if adv <= -sl:
            return -sl
        if fav >= tp:
            return tp
        if b["et"].time() >= CLOSE:
            break
    last = [b for b in day if b["et"].time() <= CLOSE]
    if not last:
        return 0.0
    return direction * (last[-1]["c"] - entry_px) / entry_px


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--fee-bps", type=float, default=10.0)  # perp taker, both legs
    a = ap.parse_args()
    fee = a.fee_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    all_rows: list[dict] = []
    per_symbol: dict[str, list[dict]] = {}
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        for sym in SYMBOLS:
            try:
                bars = fetch_bars(c, sym, start, end)
            except Exception as exc:
                print(f"{sym}: {exc}", file=sys.stderr)
                continue
            rows = []
            for _d, day in sorted(by_day(bars).items()):
                a0 = at_or_after(day, EARLY_START)
                a7 = at_or_after(day, EARLY_END)
                a930 = at_or_after(day, OPEN)
                if not (a0 and a7 and a930) or a0["o"] <= 0:
                    continue
                if a0["et"].time() > time(5, 0):   # no real early tape that day
                    continue
                early = (a7["o"] - a0["o"]) / a0["o"]
                rest = (day[-1]["c"] - a7["o"]) / a7["o"]
                rows.append({"day": day, "early": early, "entry": a7["o"], "rest": rest})
            if len(rows) >= 60:
                per_symbol[sym] = rows
                all_rows.extend(rows)
            print(f"  {sym}: {len(rows)} usable sessions", file=sys.stderr)

    if not all_rows:
        print("no data")
        return 1
    print(f"\n{len(all_rows)} symbol-sessions across {len(per_symbol)} names\n")

    print("DOES THE 04:00-07:00 MOVE PREDICT 07:00 -> CLOSE?")
    e = [r["early"] for r in all_rows]
    rest = [r["rest"] for r in all_rows]
    em, rm = st.mean(e), st.mean(rest)
    cov = sum((x - em) * (y - rm) for x, y in zip(e, rest))
    den = (sum((x - em) ** 2 for x in e) * sum((y - rm) ** 2 for y in rest)) ** 0.5
    print(f"  correlation = {cov/den:+.3f}" if den else "  correlation = n/a")
    for th in THRESHES:
        big = [r for r in all_rows if abs(r["early"]) >= th]
        if len(big) < 20:
            continue
        cont = sum(1 for r in big if r["early"] * r["rest"] > 0)
        signed = [(1 if r["early"] > 0 else -1) * r["rest"] for r in big]
        print(f"  |early| >= {100*th:.1f}%: n={len(big):4d}  continues {100*cont/len(big):3.0f}%  "
              f"mean signed rest {100*st.mean(signed):+.3f}%")

    print("\nRULE: enter at 07:00 ET in the early move's direction (perp; cash is shut)")
    for th in THRESHES:
        picks = [r for r in all_rows if abs(r["early"]) >= th]
        if len(picks) < 20:
            continue
        print(f"\n  |early| >= {100*th:.1f}%  ({len(picks)} trades)")
        print("        " + "  ".join(f"SL {100*s:g}%".rjust(16) for s in SLS))
        pos = 0
        for tp in TPS:
            cells = []
            for sl in SLS:
                rets = [simulate(r["day"], 1 if r["early"] > 0 else -1, r["entry"], tp, sl)
                        for r in picks]
                s = stats(rets, fee)
                pos += s["net"] > 0
                pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
                cells.append(f"{100*s['net']:+7.2f}% ({pf})".rjust(16))
            print(f"  TP {100*tp:>3.0f}% " + "  ".join(cells))
        print(f"    -> {pos}/{len(TPS)*len(SLS)} cells positive")

    print("\nPER SYMBOL at |early| >= 1.0%, TP 3% / SL 1.5% (fixed, no fitting)")
    npos = 0
    for sym, rows in per_symbol.items():
        picks = [r for r in rows if abs(r["early"]) >= 0.010]
        if len(picks) < 5:
            continue
        rets = [simulate(r["day"], 1 if r["early"] > 0 else -1, r["entry"], 0.03, 0.015)
                for r in picks]
        s = stats(rets, fee)
        npos += s["net"] > 0
        pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
        print(f"  {sym:7s} n={s['n']:>3d}  net {100*s['net']:>+7.2f}%  win {100*s['win']:>3.0f}%  PF {pf}")
    print(f"\n  {npos}/{len(per_symbol)} symbols net-positive")
    print(f"(fee {a.fee_bps:g}bps round-trip = perp taker; fills at the level; cash tape as proxy "
          f"for the perp's own path)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
