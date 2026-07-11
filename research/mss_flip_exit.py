"""User variant #2: keep the TP; drop SL and the Asia-open flatten; the position
closes when an OPPOSITE-direction MSS signal arrives (filled, like everything
else, at the next bar's open). Two readings, both measured:

  flip_close   — opposite signal just closes the position; next entry waits for
                 a fresh signal while flat.
  flip_reverse — opposite signal closes AND opens the new direction at the same
                 bar open (stop-and-reverse).

Unchanged: one position at a time, same-direction signals ignored while open,
sweep-state reset at Asia open (that is signal logic, not an exit), next-bar-open
fills, TP checked intra-bar. Positions may now span days; a position still open
at data end is dropped and counted. Fee stays 10bps RT per trade (a reverse pays
each trade's own entry+exit side, which is what actually trades).

Faithfulness guard: mode="baseline" (SL on, EOD on, no flip) must reproduce the
verified 311 trades exactly — asserted before the variants are trusted.

Post-hoc note: ~44th look at the same 7 months; a positive is a candidate only.

    python research/mss_flip_exit.py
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


def run3(sym: str, bars: list[list], mode: str) -> tuple[list[dict], dict | None]:
    """mode: baseline | flip_close | flip_reverse.

    Returns (closed trades, still-open position dict or None)."""
    flip = mode in ("flip_close", "flip_reverse")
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
    pending = None            # ("open",d,sl,tp) | ("close",d,sl,tp)
    trades: list[dict] = []

    for i in range(n):
        ms, o, h, l, c = bars[i][0], bars[i][1], bars[i][2], bars[i][3], bars[i][4]
        hr = hrs[i]

        def close(px: float, tag: str) -> None:
            nonlocal pos
            d = pos["dir"]
            trades.append({"sym": sym, "dir": d, "entry": pos["entry"], "exit": px,
                           "sl": pos["sl"], "tp": pos["tp"], "tag": tag,
                           "ret": d * (px - pos["entry"]) / pos["entry"],
                           "i_in": pos["i_in"], "i_out": i,
                           "t_in": pos["t_in"], "t_out": ms})
            pos = None

        if pending is not None:
            kind, d, sl, tp = pending
            if kind == "close":
                close(o, "flip")
                if mode == "flip_reverse":
                    pos = {"dir": d, "entry": o, "sl": sl, "tp": tp, "i_in": i, "t_in": ms}
            else:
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

        if new_flags["asia"]:
            if not flip and pos:
                close(o, "eod")
            swept_hi = swept_lo = False

        if pos:
            d, sl, tp = pos["dir"], pos["sl"], pos["tp"]
            hit_sl = (not flip) and ((l <= sl) if d > 0 else (h >= sl))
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
                sl_, tp_ = ext_hi, (tgt_bear if not math.isnan(tgt_bear) else c - (ext_hi - c) * 2)
                tp_ = min(tp_, c * 0.9999)
                if pos is None and pending is None:
                    pending = ("open", -1, sl_, tp_)
                elif flip and pos is not None and pos["dir"] > 0 and pending is None:
                    pending = ("close", -1, sl_, tp_)
            if swept_lo and not math.isnan(shift_bull) and c > shift_bull and i > ext_lo_i:
                swept_lo = False
                sl_, tp_ = ext_lo, (tgt_bull if not math.isnan(tgt_bull) else c + (c - ext_lo) * 2)
                tp_ = max(tp_, c * 1.0001)
                if pos is None and pending is None:
                    pending = ("open", 1, sl_, tp_)
                elif flip and pos is not None and pos["dir"] < 0 and pending is None:
                    pending = ("close", 1, sl_, tp_)

    for tr in trades:
        tr["hold_min"] = int((tr["t_out"] - tr["t_in"]) / 60000)
    return trades, pos


def report(lbl: str, pool: list[dict], dropped: int) -> None:
    g, nt = metrics(pool, 0.0), metrics(pool, FEE_RT)
    sa, _ = sharpe_annual(pool, FEE_RT)
    tags = defaultdict(int)
    for t in pool:
        tags[t["tag"]] += 1
    print(f"-- {lbl} --  (veri sonunda açık kalan: {dropped})")
    print(line("brüt", g))
    print(line("net @10bps", nt))
    print(f"  Sharpe(trade) {nt['sharpe_trade']:+.3f} | Sharpe(günlük √365) {sa:+.2f}"
          f" | bileşik maxDD {nt['mdd_comp']:.1f}% | en uzun DD {nt['dd_days']:.0f} gün")
    print(f"  çıkışlar {dict(tags)} | medyan tutuş {st.median([t['hold_min'] for t in pool]):.0f}dk"
          f" | p90 {sorted(t['hold_min'] for t in pool)[int(.9*len(pool))]/60:.0f}sa")
    mid = len(pool) // 2
    print(line("ilk yarı (net)", metrics(pool[:mid], FEE_RT)))
    print(line("ikinci yarı", metrics(pool[mid:], FEE_RT)))
    worst = sorted(pool, key=lambda t: t["ret"])[:3]
    print("  en kötü 3: " + " | ".join(
        f"{t['sym']} {1e4*t['ret']:+.0f}bps ({t['tag']},{t['hold_min']/60:.0f}sa)" for t in worst))
    print()


def main() -> int:
    pools = {"flip_close": [], "flip_reverse": []}
    drops = {"flip_close": 0, "flip_reverse": 0}
    base_pool = []
    for sym in SYMS:
        path = os.path.join(CACHE, f"{sym}.json")
        if not os.path.exists(path):
            continue
        bars = json.load(open(path))
        base = run_full(sym, bars)
        chk, _ = run3(sym, bars, "baseline")
        same = len(base) == len(chk) and all(
            abs(a["ret"] - b["ret"]) < 1e-12 and a["tag"] == b["tag"] and a["t_in"] == b["t_in"]
            for a, b in zip(base, chk))
        assert same, f"{sym}: baseline modu sapmış"
        base_pool += base
        for m in pools:
            tr, open_pos = run3(sym, bars, m)
            pools[m] += tr
            drops[m] += 1 if open_pos else 0
    print(f"sadakat: baseline modu {len(base_pool)} trade'i birebir üretti ✓\n")
    print("=" * 96)
    print("TP kalıyor; SL ve EOD yok; ters yönlü MSS sinyali pozisyonu kapatıyor\n")

    base_pool.sort(key=lambda t: t["t_out"])
    report("BASELINE (orijinal)", base_pool, 0)
    for m in ("flip_close", "flip_reverse"):
        pools[m].sort(key=lambda t: t["t_out"])
        report("FLIP-CLOSE (sadece kapat)" if m == "flip_close" else
               "FLIP-REVERSE (kapat + ters gir)", pools[m], drops[m])

    print("PER SYMBOL — flip_close (net @10bps):")
    for sym in SYMS:
        ts = [t for t in pools["flip_close"] if t["sym"] == sym]
        if len(ts) >= 2:
            print(line(sym, metrics(ts, FEE_RT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
