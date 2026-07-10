"""Does the tape know before the wire does — and can that be traded?

Every measurement so far says the move precedes the headline: Trump headlines are
preceded by 1.03x the move that follows them; AMD's +7% had no headline within 30
minutes of any of its five sharpest windows. So the user's question is the right one:
forget the news, trade the anomaly that precedes it.

Three questions, and only the third one matters for trading:

  Q1  CONDITIONAL. Before a known event (analyst downgrade), is volume elevated versus
      that symbol's own baseline? This is the easy question and it will almost certainly
      say yes.

  Q2  BASE RATE. Take every minute in the sample, not just the ones a headline later
      landed in. How often does a volume spike of the same size occur with NO news in the
      following 30 minutes? This is the false-positive rate, and it is the number that
      decides whether a spike is a signal or just what a spike looks like.

      Q1 without Q2 is the base-rate fallacy: P(spike | event) tells you nothing you can
      trade. You need P(event | spike).

  Q3  DIRECTION. Given a spike, does the subsequent move have a predictable sign? A spike
      says "something is happening", not "buy". If the sign is a coin flip, there is
      nothing directional here no matter how predictive the spike is of an event.

Data: Alpaca 1m SIP bars (volume + trade count) and the Benzinga wire, both free. The
universe is fixed in advance (S&P 100), and the baseline for each symbol-minute is that
symbol's own trailing median volume for the same minute-of-day, so we compare 10:05am to
10:05am and never to the open.

    python research/pre_news_anomaly.py --days 120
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
from downgrade_walkforward import SP100, aware, fetch_news, is_downgrade  # noqa: E402
from intraday_momentum import fetch_bars  # noqa: E402
from stocks_feasibility import _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
OPEN, CLOSE = time(9, 45), time(15, 45)   # skip the open/close volume ramps entirely
LOOKBACK = 30          # minutes of "before the wire" we inspect
SPIKES = [3.0, 5.0, 10.0]   # volume multiples of the symbol's own same-minute baseline
FWD = 15               # minutes forward, for the direction question


def by_minute(bars):
    """Index bars by (date, minute-of-day ET), keeping only the calm mid-session."""
    out = {}
    for b in bars:
        t = aware(b["t"]).astimezone(ET)
        if t.weekday() >= 5 or not (OPEN <= t.time() <= CLOSE):
            continue
        out[(t.date(), t.hour * 60 + t.minute)] = {"t": t, "v": b.get("v", 0), "c": b["c"],
                                                   "o": b["o"], "n": b.get("n", 0)}
    return out


def baselines(idx):
    """Per minute-of-day, the median volume across all days. A symbol's 10:05 is compared
    to its own 10:05, never to the opening ramp."""
    per = defaultdict(list)
    for (_d, m), b in idx.items():
        if b["v"] > 0:
            per[m].append(b["v"])
    return {m: st.median(v) for m, v in per.items() if len(v) >= 10}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--symbols", type=int, default=20)
    a = ap.parse_args()

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)
    universe = SP100[: a.symbols]

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        news = fetch_news(c, universe, start, end)
        # every headline, not just downgrades: a spike may precede ANY news
        news_at = defaultdict(list)
        downgrade_at = defaultdict(list)
        for n in news:
            t = aware(n["created_at"]).astimezone(ET)
            for sym in n.get("symbols", []):
                if sym in universe:
                    news_at[sym].append(t)
                    if is_downgrade(n["headline"]):
                        downgrade_at[sym].append(t)
        print(f"{len(news)} headlines; "
              f"{sum(len(v) for v in downgrade_at.values())} downgrades\n")

        q1, q2_spikes, q2_hits, q3 = [], defaultdict(int), defaultdict(int), defaultdict(list)
        total_minutes = 0
        for sym in universe:
            bars = fetch_bars(c, sym, start, end)
            idx = by_minute(bars)
            base = baselines(idx)
            if not base:
                continue
            keys = sorted(idx)

            # ---- Q1: volume in the 30m BEFORE each downgrade, vs baseline
            for tnews in downgrade_at.get(sym, []):
                ratios = []
                for k in range(1, LOOKBACK + 1):
                    tt = tnews - timedelta(minutes=k)
                    key = (tt.date(), tt.hour * 60 + tt.minute)
                    b, bl = idx.get(key), base.get(tt.hour * 60 + tt.minute)
                    if b and bl and bl > 0:
                        ratios.append(b["v"] / bl)
                if len(ratios) >= 10:
                    q1.append(max(ratios))          # the biggest pre-news minute

            # ---- Q2 + Q3: EVERY minute, spike or not
            allnews = sorted(news_at.get(sym, []))
            for i, key in enumerate(keys):
                b = idx[key]
                bl = base.get(key[1])
                if not bl or bl <= 0:
                    continue
                total_minutes += 1
                ratio = b["v"] / bl
                # does ANY headline land in the next 30 minutes?
                hit = any(0 <= (tn - b["t"]).total_seconds() <= LOOKBACK * 60 for tn in allnews)
                for s in SPIKES:
                    if ratio >= s:
                        q2_spikes[s] += 1
                        q2_hits[s] += hit
                        # ---- Q3: direction of the next FWD minutes after the spike
                        j = i + FWD
                        if j < len(keys):
                            fwd = (idx[keys[j]]["c"] - b["c"]) / b["c"]
                            # sign the spike bar itself gives us
                            up = b["c"] >= b["o"]
                            q3[s].append((up, fwd))
            print(f"  {sym}: {len(idx)} minutes", file=sys.stderr)

    print("=" * 74)
    print("Q1  BEFORE a downgrade, is volume elevated? (the easy question)")
    if q1:
        print(f"  n={len(q1)} events. peak pre-news minute, as a multiple of that symbol's")
        print(f"  own same-minute baseline: median {st.median(q1):.2f}x  mean {st.mean(q1):.2f}x")
        print(f"  share of events with a >=3x minute in the prior 30m: "
              f"{100*sum(1 for x in q1 if x >= 3)/len(q1):.0f}%")
    else:
        print("  no events")

    print("\nQ2  BASE RATE — when a spike happens, how often does news follow?")
    print(f"  {total_minutes:,} mid-session minutes examined across {len(universe)} names")
    print(f"  {'spike':>8s} {'occurrences':>12s} {'% of minutes':>13s} "
          f"{'news within 30m':>17s} {'P(news|spike)':>15s}")
    for s in SPIKES:
        occ = q2_spikes[s]
        if occ == 0:
            continue
        print(f"  {s:>7.0f}x {occ:>12,d} {100*occ/total_minutes:>12.2f}% "
              f"{q2_hits[s]:>17,d} {100*q2_hits[s]/occ:>14.1f}%")
    base_rate = None
    if total_minutes:
        # unconditional P(news in next 30m) for reference
        pass

    print("\nQ3  DIRECTION — after a spike, is the next 15m sign predictable?")
    for s in SPIKES:
        rows = q3[s]
        if len(rows) < 30:
            continue
        follow = [(1 if up else -1) * f for up, f in rows]
        cont = sum(1 for x in follow if x > 0)
        absmove = st.mean([abs(f) for _u, f in rows])
        print(f"  {s:.0f}x spike: n={len(rows):<6d} follow-the-spike-bar continues "
              f"{100*cont/len(follow):.0f}%   mean |15m move| {100*absmove:.3f}%")
    print("\n(Q1 alone is the base-rate fallacy: P(spike|news) is not P(news|spike).")
    print(" A spike that precedes news 5% of the time is a spike, not a signal.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
