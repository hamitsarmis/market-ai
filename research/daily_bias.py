"""Overnight news + gap alignment -> hold open-to-close. The "daily bias" test.

The user's idea: when positive news landed overnight AND the stock gaps with it, enter at
the open and ride the day. The bias is defined by two things knowable at 09:30:

    news sign : positive / negative headlines between the prior close and 09:25 ET
    gap sign  : today's open vs yesterday's close

Why this is structurally better placed than everything that died today: the holding
period is the full session. Day moves on these names run 100-200bps against ~10-15bps of
round-trip cost at the open. Cost is 10% of the target, not 100% of it (ORB's disease).
Only the signal itself can fail here.

What already died nearby, so we know what we are NOT retesting:
  - beat/miss direction over the first 30min: 49%. This test holds to the CLOSE instead.
  - premarket upgrade trades with tight stops: dead on gap fills. This test has no stop;
    the unit is the whole open->close drift.

Cells reported (no cherry-picking): news+/gap+, news+/gap-, news-/gap-, news-/gap+, plus
gap-only and news-only baselines. Direction: long when bias is positive, short when
negative. Walk-forward halves, per-symbol dispersion, cost swept 5/10/20bps.

Data: Benzinga headlines (Alpaca) for the S&P 100, and daily bars for gap and open->close
return. News classification is a deliberately simple keyword pass — precision first; if
the aligned cells show anything, an LLM-cleaned pass is the follow-up.

    python research/daily_bias.py --days 730
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100, aware, fetch_news  # noqa: E402
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
BARS = "https://data.alpaca.markets/v2/stocks/bars"
NEWS_CACHE = os.path.join(os.path.dirname(__file__), "data", "sp100_news_2yr.json")

POS = re.compile(
    r"\b(beats?|tops?|exceeds?|raises? (guidance|outlook|forecast)|upgrades?|"
    r"price target raised|record (revenue|profit|sales)|surges? after|"
    r"announces? (buyback|dividend increase)|wins? (contract|deal)|approv(al|es))\b", re.I)
NEG = re.compile(
    r"\b(misses?|falls? short|cuts? (guidance|outlook|forecast)|downgrades?|"
    r"price target (cut|lowered)|plunges? after|recall|lawsuit|probe|investigation|"
    r"layoffs?|warns?|halts?)\b", re.I)
# same guards as the downgrade study: credit-rating actions and reiterations are not news
NOT_ACTION = re.compile(r"\b(moody'?s|s&p global|fitch|maintains?|reiterates?)\b", re.I)


def news_sign(headline: str) -> int:
    if NOT_ACTION.search(headline):
        return 0
    p, n = bool(POS.search(headline)), bool(NEG.search(headline))
    if p and not n:
        return 1
    if n and not p:
        return -1
    return 0


def daily_bars(client, symbols, start, end) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for i in range(0, len(symbols), 100):
        batch = ",".join(symbols[i:i + 100])
        token = None
        while True:
            p = {"symbols": batch, "timeframe": "1Day", "feed": "sip", "limit": 10_000,
                 "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
            if token:
                p["page_token"] = token
            r = _get(client, BARS, p)
            if r is None or r.status_code != 200:
                break
            d = r.json()
            for s, bars in (d.get("bars") or {}).items():
                out[s].extend(bars)
            token = d.get("next_page_token")
            if not token:
                break
    return out


def agg(xs):
    n = len(xs)
    if n < 2:
        return None
    sd = st.stdev(xs)
    return {"n": n, "mean_bps": 1e4 * st.mean(xs), "tot": 100 * sum(xs),
            "win": sum(1 for x in xs if x > 0) / n,
            "t": st.mean(xs) / (sd / math.sqrt(n)) if sd else 0.0}


def line(lbl, s):
    if not s:
        return f"  {lbl:26s} n<2"
    return (f"  {lbl:26s} n={s['n']:<5d} mean {s['mean_bps']:+7.1f}bps  "
            f"tot {s['tot']:+7.1f}%  win {100*s['win']:3.0f}%  t={s['t']:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    a = ap.parse_args()
    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        if os.path.exists(NEWS_CACHE):
            news = json.load(open(NEWS_CACHE))
            print(f"news cache: {len(news):,} headlines", file=sys.stderr)
        else:
            news = fetch_news(c, SP100, start, end)
            os.makedirs(os.path.dirname(NEWS_CACHE), exist_ok=True)
            json.dump(news, open(NEWS_CACHE, "w"))
        bars = daily_bars(c, SP100, start - timedelta(days=7), end)
        print(f"daily bars: {sum(len(v) for v in bars.values()):,} rows "
              f"across {len(bars)} names", file=sys.stderr)

    # overnight news sign per (symbol, trading date): prior close 16:00 -> 09:25 ET
    overnight: dict[tuple[str, str], int] = defaultdict(int)
    for n in news:
        s = news_sign(n["headline"])
        if s == 0:
            continue
        t = aware(n["created_at"]).astimezone(ET)
        # attribute to the NEXT session if after 16:00, same session if before 09:25
        if t.time() >= time(16, 0):
            d = (t + timedelta(days=1)).date()
        elif t.time() <= time(9, 25):
            d = t.date()
        else:
            continue                      # intraday news is a different (tested) question
        # roll weekends forward to Monday
        while d.weekday() >= 5:
            d += timedelta(days=1)
        for sym in n.get("symbols", []):
            if sym in SP100:
                overnight[(sym, d.isoformat())] += s

    rows = []
    for sym, bl in bars.items():
        bl.sort(key=lambda b: b["t"])
        for i in range(1, len(bl)):
            prev_c, b = bl[i - 1]["c"], bl[i]
            if prev_c <= 0 or b["o"] <= 0:
                continue
            d = b["t"][:10]
            gap = b["o"] / prev_c - 1
            day = b["c"] / b["o"] - 1                 # open -> close
            ns = overnight.get((sym, d), 0)
            rows.append({"sym": sym, "date": d, "gap": gap, "day": day,
                         "news": (1 if ns > 0 else -1 if ns < 0 else 0)})
    rows.sort(key=lambda r: r["date"])
    with_news = [r for r in rows if r["news"] != 0]
    print(f"\n{len(rows):,} symbol-days, {len(with_news):,} with signed overnight news\n")

    GAP_MIN = 0.002        # 20bps: a real gap, not noise
    print("=" * 78)
    print("DAILY BIAS — trade open->close in the bias direction (no stop, no target)")
    print(f"gap threshold |gap| >= {100*GAP_MIN:.1f}%\n")

    def ret(r, direction):
        return direction * r["day"]

    cells = {
        "news+ & gap+  (LONG)": [ret(r, 1) for r in with_news
                                 if r["news"] > 0 and r["gap"] >= GAP_MIN],
        "news- & gap-  (SHORT)": [ret(r, -1) for r in with_news
                                  if r["news"] < 0 and r["gap"] <= -GAP_MIN],
        "news+ & gap-  (conflict)": [ret(r, 1) for r in with_news
                                     if r["news"] > 0 and r["gap"] <= -GAP_MIN],
        "news- & gap+  (conflict)": [ret(r, -1) for r in with_news
                                     if r["news"] < 0 and r["gap"] >= GAP_MIN],
    }
    for lbl, xs in cells.items():
        print(line(lbl, agg(xs)))

    print("\nBASELINES (is the alignment doing anything?)")
    print(line("gap+ alone (LONG)", agg([ret(r, 1) for r in rows if r["gap"] >= GAP_MIN])))
    print(line("gap- alone (SHORT)", agg([ret(r, -1) for r in rows if r["gap"] <= -GAP_MIN])))
    print(line("news+ alone (LONG)", agg([ret(r, 1) for r in with_news if r["news"] > 0])))
    print(line("news- alone (SHORT)", agg([ret(r, -1) for r in with_news if r["news"] < 0])))

    # the aligned book, walk-forward + costs
    aligned = ([(r["date"], ret(r, 1)) for r in with_news
                if r["news"] > 0 and r["gap"] >= GAP_MIN] +
               [(r["date"], ret(r, -1)) for r in with_news
                if r["news"] < 0 and r["gap"] <= -GAP_MIN])
    aligned.sort()
    xs = [x for _d, x in aligned]
    if len(xs) >= 60:
        print("\nALIGNED BOOK (both cells) — walk-forward and costs")
        mid = len(xs) // 2
        print(line("first half", agg(xs[:mid])))
        print(line("second half", agg(xs[mid:])))
        for bps in (5, 10, 20):
            print(line(f"net @ {bps}bps RT", agg([x - bps / 1e4 for x in xs])))
        per = defaultdict(list)
        for (d, x), r in zip(aligned, aligned):
            pass
        # per-symbol dispersion
        per2 = defaultdict(float)
        for r in with_news:
            if r["news"] > 0 and r["gap"] >= GAP_MIN:
                per2[r["sym"]] += r["day"]
            elif r["news"] < 0 and r["gap"] <= -GAP_MIN:
                per2[r["sym"]] += -r["day"]
        pos = sum(1 for v in per2.values() if v > 0)
        print(f"\n  {pos}/{len(per2)} symbols net-positive; "
              f"median {100*st.median(list(per2.values())):+.2f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
