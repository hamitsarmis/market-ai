"""Session Sweep & MSS on US100 (Nasdaq-100), via NQ=F futures 5m from Yahoo.

US100.cash is a CFD priced off the Nasdaq-100 futures, so NQ=F is the honest proxy —
and unlike QQQ it actually trades through the Asia session (futures run ~23h/day), which
this strategy needs: its Asia window is 20:00-00:00 New York.

Costs are the CFD reality, not crypto's: an OANDA-style US100 spread of ~1.5-2 points on
a ~30,000 index is ~0.5-0.7bp per round trip, no commission. Shown at 0 / 1 / 2 bp.

Caveat stated up front: Yahoo serves only 60 days of 5m history, and this signal fires
a few times a week -> n will be small. This is an indication, not a verdict.

    python research/mss_us100.py
"""
import json, math, statistics as st, sys, os
sys.path.insert(0, "/home/kali/market-ai/research")
import httpx
from session_sweep_mss import run, agg, line

URL = ("https://query1.finance.yahoo.com/v8/finance/chart/NQ%3DF"
       "?interval=5m&range=60d")

r = httpx.get(URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
d = r.json()["chart"]["result"][0]
ts = d["timestamp"]; q = d["indicators"]["quote"][0]
bars = []
for i, t in enumerate(ts):
    o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
    if None in (o, h, l, c):
        continue                      # session breaks / weekend nulls
    bars.append([t * 1000, float(o), float(h), float(l), float(c)])
print(f"NQ=F: {len(bars):,} dolu 5m bar "
      f"({len(ts)-len(bars)} boş atıldı)", file=sys.stderr)

trades = run(bars)
xs = [t["ret"] for t in trades]
print("=" * 74)
print(f"SESSION SWEEP & MSS — US100 (NQ=F vadeli, 5m, son 60 gün)  n={len(xs)}")
if len(xs) < 2:
    print("  n<2 — sinyal yok"); sys.exit()
for lbl, fee in (("brüt", 0.0), ("net @1bp (CFD spread)", 0.0001), ("net @2bp", 0.0002)):
    print(line(lbl, agg(xs, fee)))
tags = {}
for t in trades:
    tags[t["tag"]] = tags.get(t["tag"], 0) + 1
longs = sum(1 for t in trades if t["dir"] > 0)
print(f"\n  çıkışlar: {tags}   yön: {longs} long / {len(trades)-longs} short")
print("  trade dökümü (bps):", " ".join(f"{1e4*x:+.0f}" for x in xs))
