"""MFE/MAE + TP/SL optimisation for the Session Sweep & MSS strategy.

The port's verdict was: gross +2.1bps (sign right, size tiny), net -7.9bps at taker fees.
The suspected cause: the MSS confirmation is late, and the TP (the swept session's far
side) often sits a hair from the entry, so winners are frequently smaller than the fee.

This measures that properly:
  1. For every MSS signal, record the FULL path from entry (signal+1 open) to the EOD
     flatten (next Asia open), ignoring the strategy's own exits.
  2. MFE/MAE off that path, in units of the STRUCTURAL R (|entry - sweep extreme|) —
     the strategy's native risk unit.
  3. A TP/SL grid in R units, walk-forward: the best cell is chosen on the FIRST half
     only and applied untouched to the second. The second half's full grid is shown too,
     because a lone good cell in a sea of red is noise (the lesson this repo keeps
     re-learning).

Signal generation duplicates session_sweep_mss.run() with paths captured — kept in sync
by hand; if you change one, change the other.

    python research/mss_tpsl.py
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

SL_MULTS = [0.5, 1.0, 1.5, 2.0]          # x structural R (1.0 = the original stop)
TP_MULTS = [0.5, 1.0, 2.0, 3.0, None]    # x structural R; None = hold to EOD (original-ish)


def signals_with_paths(bars):
    """Mirror of session_sweep_mss.run(), but emits (entry, dir, R_struct, path, eod_px)."""
    n = len(bars)
    hrs = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY).hour
           for b in bars]
    run_hl = {k: [math.nan, math.nan] for k in SESS}
    active = {k: [math.nan, math.nan] for k in SESS}
    was_in = {k: False for k in SESS}
    last_hi = last_lo = math.nan
    swept_hi = swept_lo = False
    ext_hi = ext_lo = math.nan
    ext_hi_i = ext_lo_i = -10**9
    shift_bear = shift_bull = math.nan
    out, pending = [], None
    open_sig = None          # the signal currently "in a position" (one at a time)

    for i in range(n):
        o, h, l, c = bars[i][1], bars[i][2], bars[i][3], bars[i][4]
        hr = hrs[i]

        if pending is not None:
            d, sl_ref = pending
            open_sig = {"i0": i, "entry": o, "dir": d,
                        "R": abs(o - sl_ref), "path": [], "eod": None}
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
                if open_sig["R"] > 0 and len(open_sig["path"]) > 0:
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
            sw_hi = False
            for k in ("asia", "london", "ny"):
                if not math.isnan(active[k][0]) and h > active[k][0]:
                    sw_hi = True
                    active[k][0] = math.nan
            if sw_hi:
                if not swept_hi:
                    swept_hi, swept_lo = True, False
                    ext_hi, ext_hi_i, shift_bear = h, i, last_lo
                elif h > ext_hi:
                    ext_hi, ext_hi_i, shift_bear = h, i, last_lo
            sw_lo = False
            for k in ("asia", "london", "ny"):
                if not math.isnan(active[k][1]) and l < active[k][1]:
                    sw_lo = True
                    active[k][1] = math.nan
            if sw_lo:
                if not swept_lo:
                    swept_lo, swept_hi = True, False
                    ext_lo, ext_lo_i, shift_bull = l, i, last_hi
                elif l < ext_lo:
                    ext_lo, ext_lo_i, shift_bull = l, i, last_hi
            if swept_hi and i - ext_hi_i > MAX_SHIFT_BARS:
                swept_hi = False
            if swept_lo and i - ext_lo_i > MAX_SHIFT_BARS:
                swept_lo = False
            if swept_hi and not math.isnan(shift_bear) and c < shift_bear and i > ext_hi_i:
                swept_hi = False
                if open_sig is None and pending is None:
                    pending = (-1, ext_hi)
            if swept_lo and not math.isnan(shift_bull) and c > shift_bull and i > ext_lo_i:
                swept_lo = False
                if open_sig is None and pending is None:
                    pending = (1, ext_lo)
    return out


def sim(sig, sl_mult, tp_mult):
    """Return fraction P&L for one signal under (sl, tp) in R units. Same-bar -> SL."""
    e, d, R = sig["entry"], sig["dir"], sig["R"]
    sl = e - d * sl_mult * R
    tp = e + d * tp_mult * R if tp_mult else None
    for (h, l, _c) in sig["path"]:
        hit_sl = (l <= sl) if d > 0 else (h >= sl)
        hit_tp = tp is not None and ((h >= tp) if d > 0 else (l <= tp))
        if hit_sl:
            return d * (sl - e) / e
        if hit_tp:
            return d * (tp - e) / e
    return d * (sig["eod"] - e) / e


def agg(xs, fee=FEE_RT):
    net = [x - fee for x in xs]
    m = len(net)
    if m < 2:
        return None
    sd = st.stdev(net)
    w = [x for x in net if x > 0]
    lo = [-x for x in net if x < 0]
    return {"n": m, "mean": 1e4 * st.mean(net), "tot": 100 * sum(net),
            "pf": (sum(w) / sum(lo)) if lo else float("inf"),
            "win": len(w) / m, "t": st.mean(net) / (sd / math.sqrt(m)) if sd else 0.0}


def main():
    end = int((datetime.now(timezone.utc).timestamp() - 1800) * 1000)
    start = int(datetime(2025, 12, 11, tzinfo=timezone.utc).timestamp() * 1000)
    sigs = []
    with httpx.Client() as c:
        for sym in SYMS:
            bars = fetch_5m(c, sym, start, end)
            if len(bars) < 3000:
                continue
            ss = signals_with_paths(bars)
            for s in ss:
                s["sym"] = sym
                s["t0"] = None
            sigs += ss
            print(f"{sym}: {len(ss)} signal", file=sys.stderr)
    print(f"\n{len(sigs)} sinyal (yol kaydedilmiş)\n")

    # ---- MFE / MAE (stop'suz, EOD'ye kadar), yapısal R cinsinden ----
    mfes, maes = [], []
    for s in sigs:
        e, d, R = s["entry"], s["dir"], s["R"]
        mfe = mae = 0.0
        for (h, l, _c) in s["path"]:
            mfe = max(mfe, d * ((h if d > 0 else l) - e) / R)
            mae = min(mae, d * ((l if d > 0 else h) - e) / R)
        mfes.append(mfe)
        maes.append(mae)
    q = lambda v, p: sorted(v)[int(p * len(v))]
    print("MFE/MAE (stop yok, EOD'ye kadar; birim = yapısal R = giriş↔sweep-extreme)")
    print(f"  MFE: medyan {st.median(mfes):.2f}R   p25 {q(mfes,.25):.2f}   p75 {q(mfes,.75):.2f}")
    print(f"  MAE: medyan {st.median(maes):.2f}R   p25 {q(maes,.25):.2f}   p75 {q(maes,.75):.2f}")
    surv = sum(1 for m in maes if m > -1.0) / len(maes)
    deep = sum(1 for m, f in zip(maes, mfes) if m <= -1.0 and f >= 1.0) / len(sigs)
    print(f"  1R stop'a hiç değmeyen: {100*surv:.0f}%   |  1R stop'u yiyip 1R+ MFE yapan: {100*deep:.0f}%")

    # ---- TP/SL grid, walk-forward ----
    mid = len(sigs) // 2
    first, second = sigs[:mid], sigs[mid:]
    print(f"\nGRID (fee {1e4*FEE_RT:.0f}bps dahil) — İLK yarıda fit, İKİNCİ yarı gerçek test")
    best, best_key = None, None
    for slm in SL_MULTS:
        for tpm in TP_MULTS:
            a = agg([sim(s, slm, tpm) for s in first])
            if a and (best is None or a["tot"] > best["tot"]):
                best, best_key = a, (slm, tpm)
    print(f"  ilk yarının en iyisi: SL {best_key[0]}R / TP {best_key[1] or 'EOD'} → "
          f"ort {best['mean']:+.1f}bps t={best['t']:+.2f}")
    out = agg([sim(s, *best_key) for s in second])
    print(f"  İKİNCİ YARIDA: n={out['n']} ort {out['mean']:+.1f}bps  PF {out['pf']:.2f}  "
          f"win {100*out['win']:.0f}%  t={out['t']:+.2f}   <-- tek geçerli sayı\n")

    print("  ikinci yarının TAM gridi (net ort bps | t):")
    hdr = "        " + "".join(f"{('TP '+str(t)+'R') if t else 'TP EOD':>16s}" for t in TP_MULTS)
    print(hdr)
    pos = 0
    for slm in SL_MULTS:
        cells = []
        for tpm in TP_MULTS:
            a = agg([sim(s, slm, tpm) for s in second])
            pos += a["mean"] > 0
            cells.append(f"{a['mean']:+7.1f} ({a['t']:+.1f})".rjust(16))
        print(f"  SL{slm:4.1f}R" + "".join(cells))
    print(f"\n  {pos}/{len(SL_MULTS)*len(TP_MULTS)} hücre net-pozitif  "
          f"(20 hücre denendi → Bonferroni t≈3.0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
