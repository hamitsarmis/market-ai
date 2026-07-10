"""Rebuild 1-second bars for a Binance futures symbol, and list each day's biggest spikes.

Binance's futures API rejects `interval=1s`, and paging aggTrades over days costs thousands
of requests. The public dumps at data.binance.vision carry the same aggTrades as daily zips
(~2 MB each), so a week of tick data downloads in seconds.

A "spike" is one second's close-to-close move. It is reported both in percent and in units
of that day's own 1-second volatility (sigma), because a 0.2% move means something quite
different on a quiet day than on a violent one — and because the live bot's threshold is
effectively a sigma multiple, not a fixed percent.

Also reported per spike: what the price did in the following 60 seconds, in the spike's
direction. That is the number that decides whether following a spike is momentum or a
liquidity shock that reverts.

    python research/download_1s.py --symbol AMDUSDT --start 2026-07-06
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import statistics as st
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

BASE = "https://data.binance.vision/data/futures/um/daily/aggTrades"
OUT = os.path.join(os.path.dirname(__file__), "data")

# aggTrades dump columns (no header row in the futures dumps):
# agg_id, price, qty, first_id, last_id, transact_time, is_buyer_maker
COL_PRICE, COL_QTY, COL_TIME = 1, 2, 5


def fetch_day(client: httpx.Client, symbol: str, day: datetime) -> list[tuple[int, float, float]]:
    """(epoch_ms, price, qty) for one UTC day, or [] if the dump is absent."""
    url = f"{BASE}/{symbol}/{symbol}-aggTrades-{day:%Y-%m-%d}.zip"
    r = client.get(url, timeout=120)
    if r.status_code != 200:
        return []
    out = []
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        name = z.namelist()[0]
        with z.open(name) as f:
            for row in csv.reader(io.TextIOWrapper(f, "utf-8")):
                if not row or not row[COL_TIME].isdigit():
                    continue  # some dumps carry a header line
                out.append((int(row[COL_TIME]), float(row[COL_PRICE]), float(row[COL_QTY])))
    out.sort(key=lambda x: x[0])
    return out


def to_seconds(trades) -> dict[int, dict]:
    """Last price of each epoch-second, plus that second's traded quantity and print count."""
    bars: dict[int, dict] = {}
    for ms, px, qty in trades:
        s = ms // 1000
        b = bars.get(s)
        if b is None:
            bars[s] = {"c": px, "o": px, "hi": px, "lo": px, "q": qty, "n": 1}
        else:
            b["c"] = px
            b["hi"] = max(b["hi"], px)
            b["lo"] = min(b["lo"], px)
            b["q"] += qty
            b["n"] += 1
    return bars


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="AMDUSDT")
    ap.add_argument("--start", default="2026-07-06")
    ap.add_argument("--end", default=None, help="default: yesterday (today's dump is not published)")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--forward", type=int, default=60, help="seconds to follow after a spike")
    a = ap.parse_args()

    start = datetime.strptime(a.start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end = (datetime.strptime(a.end, "%Y-%m-%d").replace(tzinfo=timezone.utc) if a.end
           else datetime.now(timezone.utc) - timedelta(days=1))
    os.makedirs(OUT, exist_ok=True)

    all_bars: dict[int, dict] = {}
    per_day: dict[str, dict[int, dict]] = {}
    with httpx.Client(follow_redirects=True) as c:
        d = start
        while d <= end:
            trades = fetch_day(c, a.symbol, d)
            if not trades:
                print(f"  {d:%Y-%m-%d}: no dump", file=sys.stderr)
                d += timedelta(days=1)
                continue
            bars = to_seconds(trades)
            per_day[d.strftime("%Y-%m-%d")] = bars
            all_bars.update(bars)
            print(f"  {d:%Y-%m-%d}: {len(trades):,} trades → {len(bars):,} seconds",
                  file=sys.stderr)
            d += timedelta(days=1)

    if not all_bars:
        print("no data")
        return 1

    path = os.path.join(OUT, f"{a.symbol}_1s_{a.start}_{end:%Y-%m-%d}.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["epoch_s", "utc", "open", "high", "low", "close", "qty", "trades"])
        for s in sorted(all_bars):
            b = all_bars[s]
            w.writerow([s, datetime.fromtimestamp(s, timezone.utc).isoformat(),
                        b["o"], b["hi"], b["lo"], b["c"], round(b["q"], 6), b["n"]])
    print(f"\n{len(all_bars):,} one-second bars → {path}")
    print(f"({os.path.getsize(path)/1e6:.1f} MB)\n")

    print(f"TOP {a.top} ONE-SECOND SPIKES PER DAY  (forward = next {a.forward}s, in the spike's direction)")
    for day in sorted(per_day):
        bars = per_day[day]
        secs = sorted(bars)
        rets = {s: bars[s]["c"] / bars[s - 1]["c"] - 1
                for s in secs if s - 1 in bars and bars[s - 1]["c"] > 0}
        if len(rets) < 100:
            continue
        sigma = st.pstdev(list(rets.values()))
        # one spike per 2-minute neighbourhood, so a single event is not listed five times
        picks, used = [], []
        for s in sorted(rets, key=lambda x: -abs(rets[x])):
            if any(abs(s - u) < 120 for u in used):
                continue
            used.append(s)
            picks.append(s)
            if len(picks) >= a.top:
                break

        print(f"\n{day}   1s sigma = {1e4*sigma:.2f} bps   ({len(rets):,} traded seconds)")
        print(f"  {'time (UTC)':>10s} {'move':>9s} {'sigma':>7s} {'qty':>10s} {'prints':>7s} "
              f"{'fwd {}s'.format(a.forward):>9s}")
        for s in sorted(picks):
            mv = rets[s]
            nxt = bars.get(s + a.forward)
            fwd = ((nxt["c"] / bars[s]["c"] - 1) * (1 if mv > 0 else -1)) if nxt else None
            fwd_s = f"{100*fwd:+.3f}%" if fwd is not None else "—"
            print(f"  {datetime.fromtimestamp(s, timezone.utc):%H:%M:%S} "
                  f"{100*mv:>+8.3f}% {abs(mv)/sigma:>6.1f}σ {bars[s]['q']:>10.2f} "
                  f"{bars[s]['n']:>7d} {fwd_s:>9s}")

        follow = [(rets[s] > 0, bars[s + a.forward]["c"] / bars[s]["c"] - 1)
                  for s in picks if s + a.forward in bars]
        if follow:
            signed = [(1 if up else -1) * f for up, f in follow]
            cont = sum(1 for x in signed if x > 0)
            print(f"  → of these {len(signed)}, {cont} continued in the spike's direction "
                  f"(mean {1e4*st.mean(signed):+.1f} bps)")

    print("\nsigma is that day's own 1-second volatility, so spikes are comparable across days.")
    print("A spike that reverts is a liquidity shock; one that continues is information.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
