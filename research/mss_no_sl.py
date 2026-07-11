"""User variant: drop the SL entirely — a position runs until TP or the Asia-open
flatten. One-position-at-a-time is unchanged, which is exactly why this needs a
full state-machine re-run rather than a per-trade path sim: SL-less losers live
longer and BLOCK subsequent signals, so the trade set itself changes.

Faithfulness guard: run_var() is run_full()'s machine with a use_sl switch; with
use_sl=True it must reproduce the verified baseline trade-for-trade — asserted at
startup before the variant is trusted.

Post-hoc note, stated: the idea comes from the MFE/MAE tables (33% of stopped
trades later ran 1R+), so this is one more look at the same 7 months of data
(~42 comparisons so far). A positive here is a candidate, not a conclusion.

    python research/mss_no_sl.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import (  # noqa: E402
    FEE_RT, MAX_SHIFT_BARS, NY, PIVOT, SESS, SYMS, in_sess)
from mss_full_backtest import CACHE, line, metrics, run_full, sharpe_annual  # noqa: E402


def run_var(sym: str, bars: list[list], use_sl: bool) -> list[dict]:
    """run_full()'s state machine + use_sl switch (kept in sync BY HAND)."""
    n = len(bars)
    hrs = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY).hour
           for b in bars]
    run_hl = {k: [math.nan, math.nan] for k in SESS}
    active = {k: [math.nan, math.nan] for k in SESS}
    was_in = {k: False for k in SESS}
    last_sw_hi = last_sw_lo = math.nan
    swept_hi = swept_lo = False
    ext_hi = ext_lo = math.nan
    ext_hi_i = ext_lo_i = -10**9
    shift_bear = shift_bull = math.nan
    tgt_bear = tgt_bull = math.nan
    pos = None
    pending = None
    trades: list[dict] = []

    for i in range(n):
        ms, o, h, l, c = bars[i][0], bars[i][1], bars[i][2], bars[i][3], bars[i][4]
        hr = hrs[i]

        if pending is not None:
            d, sl, tp = pending
            pos = {"dir": d, "entry": o, "sl": sl, "tp": tp, "i_in": i, "t_in": ms}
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

        def close(px: float, tag: str) -> None:
            nonlocal pos
            d = pos["dir"]
            trades.append({"sym": sym, "dir": d, "entry": pos["entry"], "exit": px,
                           "sl": pos["sl"], "tp": pos["tp"], "tag": tag,
                           "ret": d * (px - pos["entry"]) / pos["entry"],
                           "i_in": pos["i_in"], "i_out": i,
                           "t_in": pos["t_in"], "t_out": ms})
            pos = None

        if new_flags["asia"]:
            if pos:
                close(o, "eod")
            swept_hi = swept_lo = False

        if pos:
            d, sl, tp = pos["dir"], pos["sl"], pos["tp"]
            hit_sl = use_sl and ((l <= sl) if d > 0 else (h >= sl))
            hit_tp = (h >= tp) if d > 0 else (l <= tp)
            if hit_sl:
                close(sl, "sl")
            elif hit_tp:
                close(tp, "tp")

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

    for tr in trades:
        tr["hold_min"] = int((tr["t_out"] - tr["t_in"]) / 60000)
        R = abs(tr["entry"] - tr["sl"])
        tr["realized_R"] = round(tr["dir"] * (tr["exit"] - tr["entry"]) / R, 2) if R > 0 else None
    return trades


def main() -> int:
    base_pool, var_pool = [], []
    for sym in SYMS:
        path = os.path.join(CACHE, f"{sym}.json")
        if not os.path.exists(path):
            continue
        bars = json.load(open(path))
        base = run_full(sym, bars)
        chk = run_var(sym, bars, use_sl=True)
        same = len(base) == len(chk) and all(
            abs(a["ret"] - b["ret"]) < 1e-12 and a["tag"] == b["tag"] and a["t_in"] == b["t_in"]
            for a, b in zip(base, chk))
        assert same, f"{sym}: use_sl=True kopya baseline'ı üretemedi — makine sapmış"
        base_pool += base
        var_pool += run_var(sym, bars, use_sl=False)
    print(f"sadakat: use_sl=True kopya {len(base_pool)} baseline trade'i birebir üretti ✓")

    base_pool.sort(key=lambda t: t["t_out"])
    var_pool.sort(key=lambda t: t["t_out"])

    print("\n" + "=" * 96)
    print("SL YOK — pozisyon TP ya da EOD'ye kadar açık; açıkken yeni sinyal alınmaz")
    print(f"(dikkat: trade seti değişir — baseline {len(base_pool)}, SL'siz {len(var_pool)})\n")

    for lbl, pool in (("BASELINE (SL'li)", base_pool), ("SL'SİZ", var_pool)):
        g, nt = metrics(pool, 0.0), metrics(pool, FEE_RT)
        sa, nd = sharpe_annual(pool, FEE_RT)
        tags = defaultdict(int)
        for t in pool:
            tags[t["tag"]] += 1
        print(f"-- {lbl} --")
        print(line("brüt", g))
        print(line("net @10bps", nt))
        print(f"  Sharpe(trade) {nt['sharpe_trade']:+.3f} | Sharpe(günlük √365) {sa:+.2f}"
              f" | bileşik maxDD {nt['mdd_comp']:.1f}% | en uzun DD {nt['dd_days']:.0f} gün")
        print(f"  çıkışlar {dict(tags)} | medyan tutuş "
              f"{st.median([t['hold_min'] for t in pool]):.0f}dk")
        mid = len(pool) // 2
        print(line("ilk yarı (net)", metrics(pool[:mid], FEE_RT)))
        print(line("ikinci yarı", metrics(pool[mid:], FEE_RT)))
        worst = sorted(pool, key=lambda t: t["ret"])[:3]
        print("  en kötü 3: " + " | ".join(
            f"{t['sym']} {1e4*t['ret']:+.0f}bps ({t['tag']},{t['hold_min']}dk)" for t in worst))
        print()

    print("PER SYMBOL — SL'siz (net @10bps):")
    for sym in SYMS:
        ts = [t for t in var_pool if t["sym"] == sym]
        if len(ts) >= 2:
            print(line(sym, metrics(ts, FEE_RT)))

    print("\nÇEYREKLER — SL'siz (net):")
    by_q = defaultdict(list)
    for t in var_pool:
        dt = datetime.fromtimestamp(t["t_out"] / 1000, timezone.utc)
        by_q[f"{dt.year}Q{(dt.month - 1) // 3 + 1}"].append(t)
    for k in sorted(by_q):
        print(line(k, metrics(by_q[k], FEE_RT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
