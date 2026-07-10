"""ORB on crypto perps. The one place the strategy's killer — spread — barely exists.

The stock ORB replicated (t=+8.34 on commission) but died on the real NBBO spread: median
half-spread was 0.33R against a 0.088R edge. On BTCUSDT/ETHUSDT the spread is sub-basis-
point, so R = 10% of daily ATR is enormous relative to it. If the opening-range effect
exists at all in crypto, the cost that killed it on stocks does not apply here.

The catch: crypto trades 24/7, so there is no canonical "open". But there are real anchors
where order flow clusters:
  00:00 UTC  — the daily candle boundary; funding-adjacent; many bots reset here.
  08:00 UTC  — Asia session / a funding time.
  13:30 UTC  — the US equity open (09:30 ET), where crypto often moves with risk assets.

Rules, the paper's, adapted:
  OR = first 5 minutes after the anchor.
  direction fixed by that candle (bullish close -> long, bearish -> short).
  entry = stop at OR high / low.
  stop  = entry -/+ 1R, R = 10% of the 14-day ATR.
  exit  = the anchor + HOLD_HOURS, or the stop.
  cost  = 0.10% round-trip futures taker (0.05%/side). Spread is folded into that and is
          negligible on BTC/ETH; a sweep confirms sensitivity.

Reported like the rest of the repo: per anchor, per symbol, walk-forward, t-stat, and the
OR-width relationship (does a narrow opening range predict, as it hinted on stocks?).

    python research/orb_crypto.py --symbols BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

FAPI = "https://fapi.binance.com/fapi/v1/klines"
CACHE_DIR = os.path.join(os.path.dirname(__file__), "data", "crypto_1m")
ANCHORS = [0, 8, 13.5]          # UTC hours; 13.5 = 13:30 (US equity open)
HOLD_HOURS = 8                  # hold from the anchor
ATR_DAYS = 14
STOP_ATR_FRAC = 0.10
FEE_RT = 0.001                  # 0.10% round trip, futures taker
OR_MIN = 5


def fetch_1m(client, symbol, start_ms, end_ms) -> list[list]:
    """1-minute klines, cached per symbol to disk (append-only by range)."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"{symbol}_{start_ms}_{end_ms}.json")
    if os.path.exists(path):
        return json.load(open(path))
    out, s = [], start_ms
    while s < end_ms:
        for attempt in range(4):
            try:
                r = client.get(FAPI, params={"symbol": symbol, "interval": "1m",
                                             "startTime": s, "limit": 1500}, timeout=30)
                if r.status_code == 200:
                    break
                time.sleep(1.5 * (attempt + 1))
            except Exception:
                time.sleep(1.5 * (attempt + 1))
        else:
            break
        k = r.json()
        if not isinstance(k, list) or not k:
            break
        out.extend(k)
        s = k[-1][0] + 60_000
        if len(out) % 30000 < 1500:
            print(f"    {symbol}: {len(out):,} bars", file=sys.stderr)
    json.dump(out, open(path, "w"))
    return out


def daily_atr(bars_by_day, days_sorted, i) -> float | None:
    if i < ATR_DAYS:
        return None
    trs = []
    for j in range(i - ATR_DAYS + 1, i + 1):
        d, p = bars_by_day[days_sorted[j]], bars_by_day[days_sorted[j - 1]]
        hi = max(b[2] for b in d); lo = min(b[3] for b in d)
        pc = p[-1][4]
        trs.append(max(hi - lo, abs(hi - pc), abs(lo - pc)))
    return sum(trs) / len(trs) if trs else None


def run_anchor(bars, anchor_h) -> list[dict]:
    """One trade per day for a given anchor hour."""
    by_day = defaultdict(list)
    for b in bars:
        t = datetime.fromtimestamp(b[0] / 1000, timezone.utc)
        row = [b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])]  # t,o,h,l,c
        by_day[t.date()].append(row)
    days = sorted(by_day)
    ah, am = int(anchor_h), int(round((anchor_h % 1) * 60))
    trades = []
    for i, day in enumerate(days):
        atr = daily_atr(by_day, days, i)
        if not atr or atr <= 0:
            continue
        dbars = by_day[day]
        anchor_dt = datetime(day.year, day.month, day.day, ah, am, tzinfo=timezone.utc)
        a_ms = int(anchor_dt.timestamp() * 1000)
        orb = [b for b in dbars if a_ms <= b[0] < a_ms + OR_MIN * 60_000]
        if len(orb) < OR_MIN:
            continue
        or_o, or_c = orb[0][1], orb[-1][4]
        or_h = max(b[2] for b in orb); or_l = min(b[3] for b in orb)
        bullish, bearish = or_c > or_o, or_c < or_o
        if not (bullish or bearish):
            continue
        direction = 1 if bullish else -1
        level = or_h if bullish else or_l
        R = STOP_ATR_FRAC * atr
        post = [b for b in dbars if b[0] >= a_ms + OR_MIN * 60_000
                and b[0] < a_ms + HOLD_HOURS * 3600_000]
        entry = None
        for idx, b in enumerate(post):
            if (bullish and b[2] >= level) or (bearish and b[3] <= level):
                entry, rest = level, post[idx + 1:]
                break
        if entry is None or not rest:
            continue
        stop = entry - direction * R
        exit_px = None
        for b in rest:
            if (direction > 0 and b[3] <= stop) or (direction < 0 and b[2] >= stop):
                exit_px = stop
                break
        if exit_px is None:
            exit_px = rest[-1][4]
        gross_R = direction * (exit_px - entry) / R
        fee_R = FEE_RT * entry / R          # round-trip fee expressed in R units
        trades.append({"date": day.isoformat(), "R_gross": gross_R,
                       "R_net": gross_R - fee_R, "or_width": (or_h - or_l) / atr,
                       "entry": entry, "R_dollars": R})
    return trades


def agg(rs):
    n = len(rs)
    if n < 2:
        return None
    sd = st.stdev(rs)
    return {"n": n, "sum": sum(rs), "mean": st.mean(rs),
            "win": sum(1 for x in rs if x > 0) / n,
            "t": st.mean(rs) / (sd / math.sqrt(n)) if sd else 0.0}


def show(lbl, s):
    if not s:
        return f"  {lbl:22s} n<2"
    return (f"  {lbl:22s} n={s['n']:<4d} totR {s['sum']:+7.1f}  meanR {s['mean']:+.3f}  "
            f"win {100*s['win']:3.0f}%  t={s['t']:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT")
    ap.add_argument("--days", type=int, default=365)
    a = ap.parse_args()
    symbols = a.symbols.split(",")

    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days + ATR_DAYS + 2)
    s_ms, e_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)

    all_by_anchor = defaultdict(list)     # anchor -> all trades
    per_sym_anchor = {}                   # (sym, anchor) -> trades
    with httpx.Client() as c:
        for sym in symbols:
            bars = fetch_1m(c, sym, s_ms, e_ms)
            print(f"{sym}: {len(bars):,} 1m bars", file=sys.stderr)
            for anch in ANCHORS:
                trs = run_anchor(bars, anch)
                per_sym_anchor[(sym, anch)] = trs
                for t in trs:
                    all_by_anchor[anch].append(t)

    print("=" * 74)
    print(f"CRYPTO ORB — {symbols}, {a.days}d, hold {HOLD_HOURS}h, "
          f"stop 10% ATR, fee {100*FEE_RT:.2f}% RT\n")

    for anch in ANCHORS:
        label = f"{int(anch):02d}:{int((anch%1)*60):02d} UTC"
        print(f"ANCHOR {label}")
        pooled = all_by_anchor[anch]
        print(show("  all symbols", agg([t["R_net"] for t in pooled])))
        for sym in symbols:
            trs = per_sym_anchor[(sym, anch)]
            print(show(f"  {sym}", agg([t["R_net"] for t in trs])))
        # walk-forward on the pool
        pooled.sort(key=lambda t: t["date"])
        mid = len(pooled) // 2
        wf_in = agg([t["R_net"] for t in pooled[:mid]])
        wf_out = agg([t["R_net"] for t in pooled[mid:]])
        if wf_in and wf_out:
            print(f"    walk-forward: IN t={wf_in['t']:+.2f}  OUT t={wf_out['t']:+.2f}")
        print()

    # narrow-OR check on the best anchor pool (the stock hint)
    best = max(ANCHORS, key=lambda an: (agg([t["R_net"] for t in all_by_anchor[an]]) or {"t": -9})["t"])
    pool = all_by_anchor[best]
    print(f"OR-WIDTH DECILES on the strongest anchor "
          f"({int(best):02d}:{int((best%1)*60):02d} UTC, n={len(pool)})")
    pool.sort(key=lambda t: t["or_width"])
    q = max(len(pool) // 5, 1)
    for i in range(5):
        part = pool[i * q:(i + 1) * q] if i < 4 else pool[4 * q:]
        s = agg([t["R_net"] for t in part])
        if s:
            med = st.median([t["or_width"] for t in part])
            print(f"  quintile {i+1} medOR/ATR {med:.3f}  {show('', s)[2:]}")
    print("\n(spread is folded into the 0.10% fee; on BTC/ETH it is sub-bp, so unlike the")
    print(" stock version this is not a spread-limited test.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
