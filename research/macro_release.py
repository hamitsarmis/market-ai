"""CPI / FOMC / NFP: the number is READ, not predicted. But can we still be in time?

The user's point, and it is a good one: on macro release days the direction is not a
forecast — CPI hotter than expected is risk-off, a Fed cut is risk-on. The number is
printed and the sign is known. That is structurally unlike every news hypothesis tested
so far, all of which needed an LLM to guess a direction.

The catch: the release hits at 08:30 or 14:00 ET and the market prices it in
milliseconds. Our pipeline is ~15s. So the ONLY question that matters:

    after the first minute has printed, is there anything left?

Test: take the direction of the FIRST minute after the release (that is what a 15s-late
system could have seen and followed) and ask whether the NEXT 30 minutes continue it.

    r1  = return of the 1 minute containing/after the release
    r2  = return of the following 29 minutes

If sign(r1) predicts r2 better than a coin flip, a late follower makes money.
If not, the move is complete inside the first minute, and no amount of model quality
helps — it is a latency race we lose.

Instruments: SPY and QQQ (macro-sensitive, and Binance lists perps for both, so this is
tradable 24/7 without waiting for the cash open). Release timestamps come from the
Benzinga wire, not a hardcoded calendar.

    python research/macro_release.py --days 730
"""

from __future__ import annotations

import argparse
import os
import re
import statistics as st
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
NEWS = "https://data.alpaca.markets/v1beta1/news"
BARS = "https://data.alpaca.markets/v2/stocks/bars"

EVENTS = {
    "CPI": re.compile(r"\b(cpi|consumer price index|inflation rate)\b", re.I),
    "FOMC": re.compile(r"\b(fomc|fed (holds|cuts|raises|keeps)|federal reserve (holds|cuts|raises)|"
                       r"rate decision|interest rate decision)\b", re.I),
    "NFP": re.compile(r"\b(nonfarm|non-farm|jobs report|payrolls|unemployment rate)\b", re.I),
}
SYMBOLS = ["SPY", "QQQ"]
FOLLOW_MIN = 29


def fetch_news(client, start, end) -> list[dict]:
    """Only the two windows a macro number can print in: 08:25-08:50 ET (data) and
    14:00-14:20 ET (Fed). Scanning the whole 2-year wire pulls ~1M headlines and takes
    hours; this pulls a few thousand and takes minutes. The releases are on a clock."""
    out = []
    day = start.astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0)
    last = end.astimezone(ET)
    n_days = 0
    while day <= last:
        if day.weekday() < 5:
            for h0, m0, h1, m1 in ((8, 25, 8, 50), (14, 0, 14, 20)):
                a = day.replace(hour=h0, minute=m0).astimezone(timezone.utc)
                b = day.replace(hour=h1, minute=m1).astimezone(timezone.utc)
                if b > end:
                    continue
                r = _get(client, NEWS, {"start": a.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        "end": b.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        "limit": 50, "sort": "asc"})
                if r is not None and r.status_code == 200:
                    out.extend(r.json().get("news", []))
            n_days += 1
            if n_days % 50 == 0:
                print(f"  … {n_days} days, {len(out)} headlines", file=sys.stderr)
        day += timedelta(days=1)
    return out


def bars_around(client, symbol, t0, minutes) -> list[dict]:
    r = _get(client, BARS, {
        "symbols": symbol, "timeframe": "1Min", "feed": "sip", "limit": 200,
        "start": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end": (t0 + timedelta(minutes=minutes + 2)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if r is None or r.status_code != 200:
        return []
    return r.json().get("bars", {}).get(symbol, [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--fee-bps", type=float, default=10.0)
    a = ap.parse_args()
    fee = a.fee_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        print(f"scanning the wire {start:%Y-%m-%d} → {end:%Y-%m-%d} for macro releases…")
        news = fetch_news(c, start, end)
        print(f"  {len(news)} headlines")

        # First headline per (event, day) = the release print. Later ones are commentary.
        releases: dict[tuple[str, str], datetime] = {}
        for n in news:
            h = n["headline"]
            t = datetime.fromisoformat(n["created_at"].replace("Z", "+00:00"))
            et = t.astimezone(ET)
            for name, rx in EVENTS.items():
                if not rx.search(h):
                    continue
                # macro prints land at 08:30 (data) or 14:00 (Fed) ET; ignore stray commentary
                if not ((8, 25) <= (et.hour, et.minute) <= (8, 45)
                        or (14, 0) <= (et.hour, et.minute) <= (14, 15)):
                    continue
                key = (name, et.date().isoformat())
                if key not in releases or t < releases[key]:
                    releases[key] = t
        by_event: dict[str, int] = {}
        for (name, _d) in releases:
            by_event[name] = by_event.get(name, 0) + 1
        print(f"  releases found: {by_event}\n")

        if not releases:
            print("no releases matched — the wire may not carry the print itself")
            return 1

        for sym in SYMBOLS:
            r1s, r2s = [], []
            for (name, _d), t0 in sorted(releases.items(), key=lambda kv: kv[1]):
                bars = bars_around(c, sym, t0, FOLLOW_MIN + 1)
                if len(bars) < FOLLOW_MIN + 1:
                    continue
                o1, c1 = bars[0]["o"], bars[0]["c"]
                if o1 <= 0:
                    continue
                r1 = (c1 - o1) / o1                                   # the minute we were late for
                r2 = (bars[FOLLOW_MIN]["c"] - c1) / c1                # what was left afterwards
                r1s.append(r1)
                r2s.append(r2)

            if len(r1s) < 10:
                print(f"{sym}: too few ({len(r1s)})")
                continue

            follow = [(1 if x > 0 else -1) * y for x, y in zip(r1s, r2s)]
            cont = sum(1 for f in follow if f > 0)
            net = [f - fee for f in follow]
            wins = [x for x in net if x > 0]
            gl = -sum(x for x in net if x < 0)
            pf = (sum(wins) / gl) if gl > 0 else float("inf")

            print(f"=== {sym}  (n={len(r1s)} releases) ===")
            print(f"  the first minute            : mean |r1| {100*st.mean([abs(x) for x in r1s]):.3f}%  "
                  f"max {100*max(abs(x) for x in r1s):.2f}%")
            print(f"  the next {FOLLOW_MIN} minutes        : mean |r2| {100*st.mean([abs(x) for x in r2s]):.3f}%")
            print(f"  ratio (what's left / what we missed) = "
                  f"{st.mean([abs(x) for x in r2s])/st.mean([abs(x) for x in r1s]):.2f}x")
            print(f"  FOLLOW the first minute     : continues {100*cont/len(follow):.0f}%  "
                  f"mean {100*st.mean(follow):+.3f}%  net {100*sum(net):+.2f}%  PF {pf:.2f}")
            if abs(cont / len(follow) - 0.5) < 0.08:
                print("  -> the first minute does not predict the next 29. The move is done "
                      "before a 15s-late system can act.")
            print()

    print(f"(fee {a.fee_bps:g}bps round-trip. r1 is the minute a 15s-late system would still be "
          f"inside;\n follow-the-first-minute is the most generous rule such a system could run.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
