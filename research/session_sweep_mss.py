"""Session Sweep & MSS strategy (user's Pine v6 script), ported to Binance commodity perps.

The logic, faithfully:
  - Three sessions in America/New_York: Asia 20:00-00:00, London 02:00-05:00, NY 07:00-10:00.
  - When a session ends its high/low become "active levels"; a new session of the same
    type clears them.
  - OUTSIDE any session: if a bar's high takes out an active session high, that level is
    consumed and a sweep state is armed (extreme = that high, shift level = last confirmed
    5/5 pivot low, target = the swept session's low). Mirror for lows.
  - The sweep expires after 15 bars. If, while armed, a bar CLOSES beyond the shift level,
    that is the Market Structure Shift: enter against the sweep (short after a high sweep),
    stop at the sweep extreme, TP at the swept session's opposite side (or 2R if absent).
  - One position at a time. Everything force-closed when the next Asia session opens.

Pine execution semantics preserved:
  - orders fill at the NEXT bar's open (process_orders_on_close=false default);
  - stop+limit both touched in one bar -> assume the stop (conservative);
  - pivot 5/5 confirms five bars late — no lookahead;
  - session membership by bar OPEN time, DST-aware via zoneinfo.

Where this sits against what we measured yesterday: following the session breakout on
these perps was strongly negative (mean reversion), so a strategy that FADES the sweep is
on the right side of the measured sign. Whether the MSS trigger + structure stop earn
their keep after the 10bps taker round trip is exactly what this decides.

    python research/session_sweep_mss.py
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics as st
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx

NY = ZoneInfo("America/New_York")
FAPI = "https://fapi.binance.com/fapi/v1/klines"
CACHE = os.path.join(os.path.dirname(__file__), "data", "crypto_5m")

SYMS = ["XAUUSDT", "XAGUSDT", "XPTUSDT", "XPDUSDT", "BZUSDT", "CLUSDT",
        "COPPERUSDT", "NATGASUSDT"]
PIVOT = 5
MAX_SHIFT_BARS = 15
FEE_RT = 0.0010          # 10bps taker round trip
SESS = {"asia": (20, 24), "london": (2, 5), "ny": (7, 10)}   # NY-time hours [start, end)


def fetch_5m(client, symbol, start_ms, end_ms):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{symbol}.json")
    if os.path.exists(path):
        return json.load(open(path))
    out, s = [], start_ms
    while s < end_ms:
        for a in range(4):
            try:
                r = client.get(FAPI, params={"symbol": symbol, "interval": "5m",
                                             "startTime": s, "limit": 1500}, timeout=30)
                if r.status_code == 200:
                    break
                time.sleep(1.5 * (a + 1))
            except Exception:
                time.sleep(1.5 * (a + 1))
        else:
            break
        k = r.json()
        if not isinstance(k, list) or not k:
            break
        out.extend([[b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])] for b in k])
        s = k[-1][0] + 300_000
    json.dump(out, open(path, "w"))
    return out


def in_sess(hour, lo, hi):
    return lo <= hour < hi


def run(bars):
    """One symbol. Returns closed trades: dicts with ret (fraction, gross), tag, dir."""
    n = len(bars)
    ny_hours = []
    for b in bars:
        t = datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY)
        ny_hours.append(t.hour)

    # session running high/low + active (post-session) levels
    run_hl = {k: [math.nan, math.nan] for k in SESS}      # current/last session H,L
    active = {k: [math.nan, math.nan] for k in SESS}      # armed levels after session end
    was_in = {k: False for k in SESS}

    last_sw_hi = last_sw_lo = math.nan
    swept_hi = swept_lo = False
    ext_hi = ext_lo = math.nan
    ext_hi_i = ext_lo_i = -10**9
    shift_bear = shift_bull = math.nan
    tgt_bear = tgt_bull = math.nan

    pos = None          # dict(dir, entry, sl, tp) once filled
    pending = None      # signal produced on bar i -> fills at open of i+1
    trades = []

    for i in range(n):
        o, h, l, c = bars[i][1], bars[i][2], bars[i][3], bars[i][4]
        hr = ny_hours[i]

        # --- fill pending entry at this bar's open, orders active this bar ---
        if pending is not None:
            d, sl, tp = pending
            pos = {"dir": d, "entry": o, "sl": sl, "tp": tp}
            pending = None

        # --- session bookkeeping (bar open time) ---
        new_flags = {}
        for k, (lo_h, hi_h) in SESS.items():
            inside = in_sess(hr, lo_h, hi_h)
            new = inside and not was_in[k]
            end = (not inside) and was_in[k]
            if new:
                run_hl[k] = [h, l]
                active[k] = [math.nan, math.nan]      # clear on same-type new session
            elif inside:
                run_hl[k][0] = max(run_hl[k][0], h)
                run_hl[k][1] = min(run_hl[k][1], l)
            if end:
                active[k] = [run_hl[k][0], run_hl[k][1]]
            was_in[k] = inside
            new_flags[k] = new

        # --- EOD: Asia open closes everything (fills this bar's open, faithful enough) ---
        if new_flags["asia"]:
            if pos:
                d = pos["dir"]
                trades.append({"ret": d * (o - pos["entry"]) / pos["entry"], "tag": "eod",
                               "dir": d})
                pos = None
            swept_hi = swept_lo = False

        # --- manage open position (SL first on a same-bar tie) ---
        if pos:
            d, e, sl, tp = pos["dir"], pos["entry"], pos["sl"], pos["tp"]
            hit_sl = (l <= sl) if d > 0 else (h >= sl)
            hit_tp = (h >= tp) if d > 0 else (l <= tp)
            if hit_sl:
                trades.append({"ret": d * (sl - e) / e, "tag": "sl", "dir": d})
                pos = None
            elif hit_tp:
                trades.append({"ret": d * (tp - e) / e, "tag": "tp", "dir": d})
                pos = None

        # --- pivots (confirmed PIVOT bars late; strictly greater/less) ---
        j = i - PIVOT
        if j >= PIVOT:
            ph = bars[j][2]
            if all(ph > bars[k][2] for k in range(j - PIVOT, j)) and \
               all(ph > bars[k][2] for k in range(j + 1, j + PIVOT + 1)):
                last_sw_hi = ph
            plv = bars[j][3]
            if all(plv < bars[k][3] for k in range(j - PIVOT, j)) and \
               all(plv < bars[k][3] for k in range(j + 1, j + PIVOT + 1)):
                last_sw_lo = plv

        # --- sweep + MSS, only outside every session ---
        if not any(in_sess(hr, *SESS[k]) for k in SESS):
            sweeping_hi = False
            for k in ("asia", "london", "ny"):
                lvl = active[k][0]
                if not math.isnan(lvl) and h > lvl:
                    sweeping_hi = True
                    tgt_bear = run_hl[k][1]
                    active[k][0] = math.nan
            if sweeping_hi:
                if not swept_hi:
                    swept_hi, swept_lo = True, False
                    ext_hi, ext_hi_i, shift_bear = h, i, last_sw_lo
                elif h > ext_hi:
                    ext_hi, ext_hi_i, shift_bear = h, i, last_sw_lo

            sweeping_lo = False
            for k in ("asia", "london", "ny"):
                lvl = active[k][1]
                if not math.isnan(lvl) and l < lvl:
                    sweeping_lo = True
                    tgt_bull = run_hl[k][0]
                    active[k][1] = math.nan
            if sweeping_lo:
                if not swept_lo:
                    swept_lo, swept_hi = True, False
                    ext_lo, ext_lo_i, shift_bull = l, i, last_sw_hi
                elif l < ext_lo:
                    ext_lo, ext_lo_i, shift_bull = l, i, last_sw_hi

            if swept_hi and i - ext_hi_i > MAX_SHIFT_BARS:
                swept_hi = False
            if swept_lo and i - ext_lo_i > MAX_SHIFT_BARS:
                swept_lo = False

            # MSS -> queue entry for next bar's open
            if swept_hi and not math.isnan(shift_bear) and c < shift_bear and i > ext_hi_i:
                swept_hi = False
                if pos is None and pending is None:
                    sl = ext_hi
                    tp = tgt_bear if not math.isnan(tgt_bear) else c - (sl - c) * 2
                    tp = min(tp, c * 0.9999)
                    pending = (-1, sl, tp)
            if swept_lo and not math.isnan(shift_bull) and c > shift_bull and i > ext_lo_i:
                swept_lo = False
                if pos is None and pending is None:
                    sl = ext_lo
                    tp = tgt_bull if not math.isnan(tgt_bull) else c + (c - sl) * 2
                    tp = max(tp, c * 1.0001)
                    pending = (1, sl, tp)

    return trades


def agg(xs, fee=0.0):
    net = [x - fee for x in xs]
    m = len(net)
    if m < 2:
        return None
    w = [x for x in net if x > 0]
    lo = [-x for x in net if x < 0]
    sd = st.stdev(net)
    return {"n": m, "mean": 1e4 * st.mean(net), "tot": 100 * sum(net),
            "pf": (sum(w) / sum(lo)) if lo else float("inf"),
            "win": len(w) / m, "t": st.mean(net) / (sd / math.sqrt(m)) if sd else 0.0}


def line(lbl, s):
    if not s:
        return f"  {lbl:26s} n<2"
    return ("  {:26s} n={:<4d} ort {:+7.1f}bps  tot {:+7.1f}%  PF {:.2f}  win {:3.0f}%  t={:+.2f}"
            .format(lbl, s["n"], s["mean"], s["tot"], s["pf"], 100 * s["win"], s["t"]))


def main():
    ap = argparse.ArgumentParser()
    ap.parse_args()
    end = int((datetime.now(timezone.utc).timestamp() - 1800) * 1000)
    start = int(datetime(2025, 12, 11, tzinfo=timezone.utc).timestamp() * 1000)

    pooled, by_sym = [], {}
    with httpx.Client() as c:
        for sym in SYMS:
            bars = fetch_5m(c, sym, start, end)
            if len(bars) < 3000:
                print(f"{sym}: {len(bars)} bar, atlandı", file=sys.stderr)
                continue
            tr = run(bars)
            by_sym[sym] = tr
            pooled += [(sym, t) for t in tr]
            print(f"{sym}: {len(bars):,} bar → {len(tr)} trade", file=sys.stderr)

    print("=" * 80)
    print("SESSION SWEEP & MSS — Binance emtia perp, 5m  (Pine portu; giriş: sinyal+1 açılış)")
    print(f"fee {1e4*FEE_RT:.0f}bps RT taker; aynı barda SL+TP → SL sayılır\n")
    print("PER SYMBOL (brüt | net):")
    for sym, tr in by_sym.items():
        xs = [t["ret"] for t in tr]
        g, nt = agg(xs), agg(xs, FEE_RT)
        if g:
            print(line(f"{sym} brüt", g))
            print(line(f"{'':8s} net", nt))
    allx = [t["ret"] for _s, t in pooled]
    print("\nPOOL (8 emtia):")
    print(line("brüt", agg(allx)))
    print(line("net @10bps", agg(allx, FEE_RT)))
    tags = {}
    for _s, t in pooled:
        tags[t["tag"]] = tags.get(t["tag"], 0) + 1
    longs = sum(1 for _s, t in pooled if t["dir"] > 0)
    print(f"\n  çıkışlar: {tags}   yön: {longs} long / {len(pooled)-longs} short")
    mid = len(allx) // 2
    print(line("ilk yarı (net)", agg(allx[:mid], FEE_RT)))
    print(line("ikinci yarı (net)", agg(allx[mid:], FEE_RT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
