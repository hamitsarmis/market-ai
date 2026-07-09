"""Is the intraday-momentum result real, or did we pick AMD because it moved?

`intraday_momentum.py` on AMD: entering at 10:00 in the direction of the 09:30-10:00 move
(when that move is >= 1%), exiting on TP 3% / SL 1.5% / close, returns ~+22% over two
years across 232 trades, with 9 of 9 grid cells positive.

AMD was chosen BECAUSE the user had noticed it moving 5-7%. That is selection on the
outcome. The honest test is out-of-symbol: fix the rule, run it on names we did not pick,
and see whether the effect is a property of the market or of AMD.

Fixed rule, no fitting: |morning| >= 1.0%, TP 3%, SL 1.5%, exit at the close otherwise.
Same fee. Symbols: Binance's equity perps (what we could actually trade), most-liquid first.

    python research/momentum_multi.py --days 365 --symbols 15
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from intraday_momentum import ENTRY, fetch_bars, sessions, simulate, stats  # noqa: E402
from stocks_feasibility import _headers, _keys  # noqa: E402

# Fixed a priori — the cell we are testing, not the best cell of a grid.
THRESH, TP, SL = 0.010, 0.03, 0.015

# Deep, well-known names from Binance's EQUITY perp list. AMD is included only so the
# original result can be compared like-for-like; it does not count as validation.
SYMBOLS = ["AMD", "NVDA", "TSLA", "AAPL", "MSFT", "META", "GOOGL", "AMZN", "INTC",
           "MU", "AVGO", "QCOM", "CRM", "NFLX", "MRVL", "SMCI", "COIN", "PLTR"]


def run_symbol(client, symbol: str, start, end, fee: float) -> dict | None:
    bars = fetch_bars(client, symbol, start, end)
    days = sessions(bars)
    if len(days) < 60:
        return None
    rets = []
    n_days = 0
    for _d, day in sorted(days.items()):
        o = day[0]["o"]
        at10 = next((b for b in day if b["et"].time() >= ENTRY), None)
        if not at10 or o <= 0:
            continue
        n_days += 1
        morning = (at10["o"] - o) / o
        if abs(morning) < THRESH:
            continue
        rets.append(simulate(day, 1 if morning > 0 else -1, at10["o"], TP, SL))
    s = stats(rets, fee)
    s["sessions"] = n_days
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--symbols", type=int, default=15)
    ap.add_argument("--fee-bps", type=float, default=5.0)
    a = ap.parse_args()
    fee = a.fee_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    print(f"FIXED rule: |09:30-10:00 move| >= {100*THRESH:.1f}% -> enter that direction at 10:00, "
          f"TP {100*TP:.0f}% / SL {100*SL:.1f}% / close. fee {a.fee_bps:g}bps.\n")
    print(f"  {'symbol':8s} {'trades':>7s} {'per mo':>7s} {'net':>9s} {'win':>5s} {'PF':>6s}")

    agg: list[float] = []
    pos = tot = 0
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        for sym in SYMBOLS[: a.symbols]:
            try:
                s = run_symbol(c, sym, start, end, fee)
            except Exception as exc:
                print(f"  {sym:8s} error: {exc}", file=sys.stderr)
                continue
            if not s or s["n"] == 0:
                print(f"  {sym:8s} no data")
                continue
            pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
            per_mo = s["n"] / (s["sessions"] / 21)
            mark = "" if sym != "AMD" else "  <- the symbol we picked"
            print(f"  {sym:8s} {s['n']:>7d} {per_mo:>7.1f} {100*s['net']:>+8.2f}% "
                  f"{100*s['win']:>4.0f}% {pf:>6s}{mark}")
            if sym != "AMD":
                tot += 1
                pos += s["net"] > 0
                agg.append(s["net"])

    if tot:
        print(f"\n  OUT-OF-SYMBOL: {pos}/{tot} names net-positive on the fixed rule")
        print(f"  mean net per name: {100*sum(agg)/len(agg):+.2f}%   "
              f"median: {100*sorted(agg)[len(agg)//2]:+.2f}%")
        if pos <= tot / 2:
            print("  -> AMD was the exception. The rule does not generalise.")
        elif pos >= 0.8 * tot:
            print("  -> the effect is in the market, not in AMD. Worth a walk-forward.")
        else:
            print("  -> mixed. Weak evidence at best.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
