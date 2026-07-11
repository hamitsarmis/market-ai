"""Can an extra, entry-time-knowable filter remove the MSS strategy's losers?

This question is where backtests go to lie (ORB: 0/5 filters survived; candles: 0/4), so
the discipline is fixed before looking: a SMALL mechanism-motivated set, each cut fitted
on the FIRST half only and applied untouched to the second, the number of cuts printed
with the Bonferroni bar next to the raw one.

Filters, each with a reason to exist:
  sweep depth   : how far past the session level the sweep ran, in R. A shallow poke is a
                  liquidity grab (the fade's thesis); a deep run is a real breakout.
  bars to MSS   : fast structure break = momentum behind the reversal.
  entry window  : 00-02 NY is the deadest tape of the week; 10-20 NY is US liquidity.
  trend align   : fading against a strong 5m trend (SMA100) is how faders die.
  R size (bps)  : a tiny structural R makes the 10bps fee unbeatable by construction.
  swept session : asia/london/ny levels may not be equally "real" liquidity.

Signals are evaluated under the ORIGINAL exits (structural 1R stop, session-side TP,
EOD flatten) — the strategy as the user wrote it, not the post-hoc 2R/3R corner.

Generator duplicates session_sweep_mss.run() with features captured; kept in sync by hand.

    python research/mss_filters.py
"""

from __future__ import annotations

import math
import os
import statistics as st
import sys
from datetime import datetime, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import (  # noqa: E402
    FEE_RT, MAX_SHIFT_BARS, NY, PIVOT, SESS, SYMS, fetch_5m, in_sess)

SMA_N = 100


def gen(bars):
    n = len(bars)
    ts = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY) for b in bars]
    closes = [b[4] for b in bars]
    run_hl = {k: [math.nan, math.nan] for k in SESS}
    active = {k: [math.nan, math.nan] for k in SESS}
    was_in = {k: False for k in SESS}
    last_hi = last_lo = math.nan
    swept_hi = swept_lo = False
    ext_hi = ext_lo = math.nan
    ext_hi_i = ext_lo_i = -10**9
    shift_bear = shift_bull = math.nan
    lvl_hi = lvl_lo = math.nan          # the session level that armed the sweep
    sess_hi = sess_lo = ""
    tgt_bear = tgt_bull = math.nan
    out, pending, open_sig = [], None, None

    for i in range(n):
        o, h, l, c = bars[i][1], bars[i][2], bars[i][3], bars[i][4]
        hr = ts[i].hour

        if pending is not None:
            f = pending
            R = abs(o - f["sl_ref"])
            open_sig = {**f, "entry": o, "R": R, "path": [], "eod": None,
                        "R_bps": 1e4 * R / o if o else 0.0}
            pending = None

        new_flags = {}
        for k, (lo_h, hi_h) in SESS.items():
            inside = in_sess(hr, lo_h, hi_h)
            new = inside and not was_in[k]
            end = (not inside) and was_in[k]
            if new:
                run_hl[k] = [h, l]
                active[k] = [math.nan, math.nan]
            elif inside:
                run_hl[k][0] = max(run_hl[k][0], h)
                run_hl[k][1] = min(run_hl[k][1], l)
            if end:
                active[k] = [run_hl[k][0], run_hl[k][1]]
            was_in[k] = inside
            new_flags[k] = new

        if new_flags["asia"]:
            if open_sig:
                open_sig["eod"] = o
                if open_sig["R"] > 0 and open_sig["path"]:
                    out.append(open_sig)
                open_sig = None
            swept_hi = swept_lo = False

        if open_sig is not None:
            open_sig["path"].append((h, l, c))

        j = i - PIVOT
        if j >= PIVOT:
            ph = bars[j][2]
            if all(ph > bars[k][2] for k in range(j - PIVOT, j)) and \
               all(ph > bars[k][2] for k in range(j + 1, j + PIVOT + 1)):
                last_hi = ph
            plv = bars[j][3]
            if all(plv < bars[k][3] for k in range(j - PIVOT, j)) and \
               all(plv < bars[k][3] for k in range(j + 1, j + PIVOT + 1)):
                last_lo = plv

        if not any(in_sess(hr, *SESS[k]) for k in SESS):
            for k in ("asia", "london", "ny"):
                if not math.isnan(active[k][0]) and h > active[k][0]:
                    lvl_hi, sess_hi, tgt_bear = active[k][0], k, run_hl[k][1]
                    active[k][0] = math.nan
                    if not swept_hi:
                        swept_hi, swept_lo = True, False
                        ext_hi, ext_hi_i, shift_bear = h, i, last_lo
                    elif h > ext_hi:
                        ext_hi, ext_hi_i, shift_bear = h, i, last_lo
            if swept_hi and h > ext_hi:                      # extreme extends w/o new level
                ext_hi, ext_hi_i, shift_bear = h, i, last_lo
            for k in ("asia", "london", "ny"):
                if not math.isnan(active[k][1]) and l < active[k][1]:
                    lvl_lo, sess_lo, tgt_bull = active[k][1], k, run_hl[k][0]
                    active[k][1] = math.nan
                    if not swept_lo:
                        swept_lo, swept_hi = True, False
                        ext_lo, ext_lo_i, shift_bull = l, i, last_hi
                    elif l < ext_lo:
                        ext_lo, ext_lo_i, shift_bull = l, i, last_hi
            if swept_lo and l < ext_lo:
                ext_lo, ext_lo_i, shift_bull = l, i, last_hi
            if swept_hi and i - ext_hi_i > MAX_SHIFT_BARS:
                swept_hi = False
            if swept_lo and i - ext_lo_i > MAX_SHIFT_BARS:
                swept_lo = False

            sma = (sum(closes[i - SMA_N:i]) / SMA_N) if i >= SMA_N else math.nan
            if swept_hi and not math.isnan(shift_bear) and c < shift_bear and i > ext_hi_i:
                swept_hi = False
                if open_sig is None and pending is None:
                    Rd = ext_hi - c
                    pending = {"dir": -1, "sl_ref": ext_hi, "tp": tgt_bear,
                               "depth_R": (ext_hi - lvl_hi) / Rd if Rd > 0 else 0.0,
                               "bars_mss": i - ext_hi_i, "sess": sess_hi,
                               "hour": hr,
                               "with_trend": (c < sma) if not math.isnan(sma) else None}
            if swept_lo and not math.isnan(shift_bull) and c > shift_bull and i > ext_lo_i:
                swept_lo = False
                if open_sig is None and pending is None:
                    Rd = c - ext_lo
                    pending = {"dir": 1, "sl_ref": ext_lo, "tp": tgt_bull,
                               "depth_R": (lvl_lo - ext_lo) / Rd if Rd > 0 else 0.0,
                               "bars_mss": i - ext_lo_i, "sess": sess_lo,
                               "hour": hr,
                               "with_trend": (c > sma) if not math.isnan(sma) else None}
    return out


def pnl_original(s):
    """Original exits: SL at sweep extreme, TP at the swept session's far side, EOD."""
    e, d = s["entry"], s["dir"]
    sl = s["sl_ref"]
    tp = s["tp"]
    if math.isnan(tp) or (d > 0 and tp <= e) or (d < 0 and tp >= e):
        tp = e + d * 2 * abs(e - sl)
    for (h, l, _c) in s["path"]:
        if (l <= sl) if d > 0 else (h >= sl):
            return d * (sl - e) / e
        if (h >= tp) if d > 0 else (l <= tp):
            return d * (tp - e) / e
    return d * (s["eod"] - e) / e


def agg(xs):
    net = [x - FEE_RT for x in xs]
    m = len(net)
    if m < 2:
        return None
    sd = st.stdev(net)
    return {"n": m, "mean": 1e4 * st.mean(net),
            "win": sum(1 for x in net if x > 0) / m,
            "t": st.mean(net) / (sd / math.sqrt(m)) if sd else 0.0}


def main():
    end = int((datetime.now(timezone.utc).timestamp() - 1800) * 1000)
    start = int(datetime(2025, 12, 11, tzinfo=timezone.utc).timestamp() * 1000)
    sigs = []
    with httpx.Client() as c:
        for sym in SYMS:
            bars = fetch_5m(c, sym, start, end)
            if len(bars) < 3000:
                continue
            sigs += gen(bars)
    for s in sigs:
        s["pnl"] = pnl_original(s)
    print(f"{len(sigs)} sinyal — orijinal çıkışlar, fee {1e4*FEE_RT:.0f}bps\n")
    base = agg([s["pnl"] for s in sigs])
    print("  baseline: n={} ort {:+.1f}bps win {:.0f}% t={:+.2f}\n".format(
        base["n"], base["mean"], 100 * base["win"], base["t"]))

    mid = len(sigs) // 2
    first, second = sigs[:mid], sigs[mid:]

    med_depth = st.median([s["depth_R"] for s in sigs])
    med_bars = st.median([s["bars_mss"] for s in sigs])
    med_rbps = st.median([s["R_bps"] for s in sigs])
    FILTERS = [
        ("sweep SIĞ (depth<med)", lambda s: s["depth_R"] < med_depth),
        ("sweep DERİN (depth>=med)", lambda s: s["depth_R"] >= med_depth),
        ("hızlı MSS (bars<med)", lambda s: s["bars_mss"] < med_bars),
        ("yavaş MSS (bars>=med)", lambda s: s["bars_mss"] >= med_bars),
        ("US saatleri (10-20 NY)", lambda s: 10 <= s["hour"] < 20),
        ("ölü saat DIŞI (not 0-2)", lambda s: not (0 <= s["hour"] < 2)),
        ("trend İLE (fade=trend yönü)", lambda s: s["with_trend"] is True),
        ("trende KARŞI", lambda s: s["with_trend"] is False),
        ("büyük R (>=med bps)", lambda s: s["R_bps"] >= med_rbps),
        ("asia seviyesi", lambda s: s["sess"] == "asia"),
        ("london seviyesi", lambda s: s["sess"] == "london"),
        ("ny seviyesi", lambda s: s["sess"] == "ny"),
    ]
    print("  {:30s} {:>18s}   {:>26s}".format("filtre", "İLK yarı", "İKİNCİ yarı (geçerli)"))
    tried = 0
    for name, f in FILTERS:
        a, b = agg([s["pnl"] for s in first if f(s)]), agg([s["pnl"] for s in second if f(s)])
        tried += 1
        fa = "n={:<3d} {:+6.1f}bps".format(a["n"], a["mean"]) if a else "n<2"
        fb = "n={:<3d} {:+6.1f}bps t={:+.2f}".format(b["n"], b["mean"], b["t"]) if b else "n<2"
        print("  {:30s} {:>18s}   {:>26s}".format(name, fa, fb))
    print("\n  {} filtre denendi → Bonferroni t≈{:.1f}; ham eşik 1.96".format(
        tried, abs(st.NormalDist().inv_cdf(0.025 / tried))))
    print("  Geçerli sayı: İLK yarıda pozitif OLAN ve İKİNCİ yarıda t>eşik tutan filtre.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
