"""Deterministic audit of mss_full_backtest.py.

Four checks, all machine-decidable (an agent panel was rate-limited; this is stronger
anyway for these questions):

1. EQUIVALENCE — session_sweep_mss.run() (the canonical Pine port) and
   mss_full_backtest.run_full() are run on the SAME cached full-history bars; every
   trade must match in (ret, tag, dir), same count, same order. This is the whole
   port-fidelity question, settled by execution instead of code review.
2. DATA INTEGRITY — every cache file in data/crypto_5m_full/: timestamps strictly
   monotonic, spaced exactly 300s (gap count reported), no duplicates, last bar closed.
3. INDEPENDENT METRICS — PF / win rate / mean / total / additive max drawdown /
   per-trade Sharpe recomputed from data/mss_full_trades.jsonl with fresh code that
   imports NOTHING from the backtest, printed for comparison against the report.
   (JSONL returns are rounded to 0.1bps, so tolerances are loose but formula bugs
   — double fee, unsorted equity, PF on gross — would show immediately.)
4. SPOT-CHECK — seeded-random trades re-simulated bar-by-bar from the raw cache with
   a minimal independent exit engine (EOD-at-Asia-open first, then SL-first-on-ties);
   entry price, exit price, tag, exit time, and both MFE/MAE windows must reproduce.

    python research/mss_full_verify.py
"""

from __future__ import annotations

import json
import math
import os
import random
import statistics as st
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import FEE_RT, SYMS, run  # noqa: E402
from mss_full_backtest import CACHE, OUT_JSONL, run_full  # noqa: E402

NY = ZoneInfo("America/New_York")
FAILS = 0


def check(ok: bool, msg: str) -> None:
    global FAILS
    print(("  OK   " if ok else "  FAIL ") + msg)
    if not ok:
        FAILS += 1


def main() -> int:
    # ---- 1 + 2: per-symbol equivalence and cache integrity ----
    print("1/2) run() ≡ run_full() + cache bütünlüğü")
    bars_by_sym = {}
    for sym in SYMS:
        path = os.path.join(CACHE, f"{sym}.json")
        if not os.path.exists(path):
            check(False, f"{sym}: cache yok")
            continue
        bars = json.load(open(path))
        bars_by_sym[sym] = bars
        mono = all(b[0] - a[0] == 300_000 for a, b in zip(bars, bars[1:]))
        gaps = sum(1 for a, b in zip(bars, bars[1:]) if b[0] - a[0] != 300_000)
        dupes = len(bars) - len({b[0] for b in bars})
        closed = bars[-1][0] + 300_000 <= time.time() * 1000
        check(dupes == 0 and closed,
              f"{sym}: {len(bars):,} bar, gap={gaps}, dup={dupes}, son bar kapalı={closed}, "
              f"tam 300s aralık={mono}")
        a, b = run(bars), run_full(sym, bars)
        same = len(a) == len(b) and all(
            abs(x["ret"] - y["ret"]) < 1e-12 and x["tag"] == y["tag"] and x["dir"] == y["dir"]
            for x, y in zip(a, b))
        check(same, f"{sym}: kanonik run() {len(a)} trade == run_full() {len(b)} trade")

    # ---- 3: independent metric recompute from the JSONL ----
    print("\n3) bağımsız metrik hesabı (JSONL'den, backtest kodu import edilmeden)")
    recs = [json.loads(ln) for ln in open(OUT_JSONL)]
    recs.sort(key=lambda r: r["t_out"])          # ISO strings sort chronologically
    net = [r["ret_bps_net"] / 1e4 for r in recs]
    wins = [x for x in net if x > 0]
    losses = [-x for x in net if x < 0]
    m = len(net)
    mean, sd = st.mean(net), st.stdev(net)
    eq = peak = mdd = 0.0
    for x in net:
        eq += x
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    print(f"     n={m}  ort {1e4*mean:+.2f}bps  tot {100*sum(net):+.1f}%  "
          f"PF {sum(wins)/sum(losses):.3f}  win {100*len(wins)/m:.1f}%  "
          f"t {mean/(sd/math.sqrt(m)):+.2f}  maxDD {100*mdd:.1f}pp  "
          f"Sharpe(trade) {mean/sd:+.3f}")
    print("     rapor:  n=311  ort -7.9bps  tot -24.4%  PF 0.73  win 30%  "
          "t -1.74  maxDD 25.0pp  Sharpe(trade) -0.098")
    check(abs(1e4 * mean - (-7.9)) < 0.2, "ortalama ±0.2bps içinde")
    check(abs(sum(wins) / sum(losses) - 0.73) < 0.02, "PF ±0.02 içinde")
    check(abs(100 * mdd - 25.0) < 0.5, "maxDD ±0.5pp içinde")

    # ---- 4: seeded spot-check against raw bars ----
    print("\n4) rastgele trade'leri ham cache'ten yeniden simüle et (seed=42, 10 trade)")
    full = []
    for sym in SYMS:
        if sym in bars_by_sym:
            full += run_full(sym, bars_by_sym[sym])
    full.sort(key=lambda t: (t["t_out"], t["sym"]))
    rng = random.Random(42)
    for t in rng.sample(full, 10):
        bars = bars_by_sym[t["sym"]]
        n = len(bars)
        hrs = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY).hour
               for b in bars]
        asia_new = [hrs[i] >= 20 and (i == 0 or hrs[i - 1] < 20)
                    for i in range(n)]          # gapless bars → equals bookkeeping
        i0 = next(i for i in range(n) if bars[i][0] == t["t_in"])
        d, e, sl, tp = t["dir"], t["entry"], t["sl"], t["tp"]
        exit_px = tag = i1 = None
        for i in range(i0, n):
            _, o, h, l, _c = bars[i]
            if asia_new[i]:
                exit_px, tag, i1 = o, "eod", i
                break
            if (l <= sl) if d > 0 else (h >= sl):
                exit_px, tag, i1 = sl, "sl", i
                break
            if (h >= tp) if d > 0 else (l <= tp):
                exit_px, tag, i1 = tp, "tp", i
                break
        ok = (tag == t["tag"] and exit_px is not None
              and abs(exit_px - t["exit"]) < 1e-9 and bars[i1][0] == t["t_out"]
              and abs(e - bars[i0][1]) < 1e-9)
        # MFE/MAE both windows
        R = abs(e - sl)
        last = i1 if tag in ("sl", "tp") else i1 - 1
        mfe = mae = 0.0
        for k in range(i0, last + 1):
            mfe = max(mfe, d * ((bars[k][2] if d > 0 else bars[k][3]) - e))
            mae = min(mae, d * ((bars[k][3] if d > 0 else bars[k][2]) - e))
        if R > 0:
            ok = ok and abs(round(mfe / R, 2) - t["mfe_R"]) < 0.011 \
                     and abs(round(mae / R, 2) - t["mae_R"]) < 0.011
        j = i0 + 1
        while j < n and not asia_new[j]:
            j += 1
        mfn = man = 0.0
        for k in range(i0, min(j - 1, n - 1) + 1):
            mfn = max(mfn, d * ((bars[k][2] if d > 0 else bars[k][3]) - e))
            man = min(man, d * ((bars[k][3] if d > 0 else bars[k][2]) - e))
        if R > 0:
            ok = ok and abs(round(mfn / R, 2) - t["mfe_nostop_R"]) < 0.011 \
                     and abs(round(man / R, 2) - t["mae_nostop_R"]) < 0.011
        check(ok, f"{t['sym']} {datetime.fromtimestamp(t['t_in']/1000, timezone.utc):%m-%d %H:%M} "
                  f"{'L' if d > 0 else 'S'} {tag}: giriş/çıkış/MFE/MAE yeniden üretildi")

    print(f"\n{'TEMİZ — tüm kontroller geçti' if FAILS == 0 else f'{FAILS} KONTROL BAŞARISIZ'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
