"""The exit-architecture variants, re-run on 15-minute candles.

Same machinery as the 5m runs — run_full (baseline), mss_no_sl.run_var (SL
dropped, TP/EOD only), mss_flip_exit.run3 (SL+EOD dropped, opposite-signal
close / reverse) — fed 15m resampled bars (UTC buckets, final partial bucket
dropped). Pine semantics scale with the chart timeframe exactly as on
TradingView: pivots 5/5 bars, sweep expiry 15 bars, fills at next 15m open.

Fidelity guards re-asserted at 15m: run_var(use_sl=True) and run3("baseline")
must both reproduce run_full's 15m trades exactly.

Post-hoc note: ~49th look at the same 7 months, and the 15m axis was opened
after seeing 5m results. Candidates only, never conclusions.

    python research/mss_variants_15m.py
"""

from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import FEE_RT, SYMS  # noqa: E402
from mss_full_backtest import CACHE, line, metrics, run_full, sharpe_annual  # noqa: E402
from mss_timeframes import resample  # noqa: E402
from mss_no_sl import run_var  # noqa: E402
from mss_flip_exit import run3  # noqa: E402

TF = 15


def report(lbl: str, pool: list[dict], dropped: int = 0) -> None:
    pool.sort(key=lambda t: t["t_out"])
    g, nt = metrics(pool, 0.0), metrics(pool, FEE_RT)
    sa, _ = sharpe_annual(pool, FEE_RT)
    tags = defaultdict(int)
    for t in pool:
        tags[t["tag"]] += 1
    for t in pool:
        t.setdefault("hold_min", int((t["t_out"] - t["t_in"]) / 60000))
    print(f"-- {lbl} --" + (f"  (veri sonunda açık: {dropped})" if dropped else ""))
    print(line("brüt", g))
    print(line("net @10bps", nt))
    print(f"  Sharpe(günlük √365) {sa:+.2f} | bileşik maxDD {nt['mdd_comp']:.1f}%"
          f" | çıkışlar {dict(tags)} | medyan tutuş {st.median([t['hold_min'] for t in pool])/60:.1f}sa"
          f" | p90 {sorted(t['hold_min'] for t in pool)[int(.9*len(pool))]/60:.0f}sa")
    mid = len(pool) // 2
    print(line("ilk yarı (net)", metrics(pool[:mid], FEE_RT)))
    print(line("ikinci yarı", metrics(pool[mid:], FEE_RT)))
    worst = sorted(pool, key=lambda t: t["ret"])[:3]
    print("  en kötü 3: " + " | ".join(
        f"{t['sym']} {1e4*t['ret']:+.0f}bps ({t['tag']},{t['hold_min']/60:.0f}sa)" for t in worst))
    print()


def main() -> int:
    pools = {"baseline": [], "no_sl": [], "flip_close": [], "flip_reverse": []}
    drops = defaultdict(int)
    for sym in SYMS:
        path = os.path.join(CACHE, f"{sym}.json")
        if not os.path.exists(path):
            continue
        bars = resample(json.load(open(path)), TF)
        base = run_full(sym, bars)
        chk1 = run_var(sym, bars, use_sl=True)
        chk2, _ = run3(sym, bars, "baseline")
        for chk, name in ((chk1, "run_var"), (chk2, "run3")):
            same = len(base) == len(chk) and all(
                abs(a["ret"] - b["ret"]) < 1e-12 and a["tag"] == b["tag"]
                and a["t_in"] == b["t_in"] for a, b in zip(base, chk))
            assert same, f"{sym}: {name} baseline modu 15m'de sapmış"
        pools["baseline"] += base
        pools["no_sl"] += run_var(sym, bars, use_sl=False)
        for m in ("flip_close", "flip_reverse"):
            tr, open_pos = run3(sym, bars, m)
            pools[m] += tr
            drops[m] += 1 if open_pos else 0
    print(f"sadakat: iki varyant makinesi de 15m baseline'ı birebir üretti "
          f"({len(pools['baseline'])} trade) ✓\n")
    print("=" * 96)
    print(f"15 DAKİKALIK MUMLAR — dört çıkış mimarisi (fee {1e4*FEE_RT:.0f}bps RT)\n")
    report("BASELINE (SL+TP+EOD)", pools["baseline"])
    report("SL'SİZ (TP/EOD)", pools["no_sl"])
    report("FLIP-CLOSE (TP / ters sinyalde kapat)", pools["flip_close"], drops["flip_close"])
    report("FLIP-REVERSE (TP / ters sinyalde dön)", pools["flip_reverse"], drops["flip_reverse"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
