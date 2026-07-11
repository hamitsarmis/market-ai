"""Does a higher timeframe move the MSS trades' MFE/MAE structure in our favor —
and if it does, is anything extractable?

Motivation (user hypothesis): on 15m/30m/1h the sweeps are larger, so the
structural R is larger in bps and the fixed 10bps fee is relatively smaller;
maybe the excursion structure that was fee-dominated on 5m becomes tradable.

Measured per timeframe (same full-history cache, resampled; run_full unchanged):
  - structural R in bps (median, IQR) and the fee as a fraction of median R;
  - in-trade and no-exit MFE/MAE (median R and bps);
  - no-exit symmetry: mean MFE_bps vs mean |MAE_bps| — if ~1, no exit harvests;
  - % of trades whose no-exit MAE never touches −1R; % stopped-then-ran-1R+;
  - then the SAME pre-registered 9 exit variants from mss_exit_families (thresholds
    are in R units, scale-free) with the same fit-first-half/eval-second protocol.

Honesty note, printed: the timeframe axis was opened AFTER seeing the 5m results,
so any positive cell here is post-hoc and would need a forward test regardless;
comparisons tried on this dataset so far: 20 grid cells + 12 filters + 8 exit
variants + reversal + 3 extra TFs × 8 variants.

    python research/mss_tf_mfemae.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import FEE_RT, SYMS  # noqa: E402
from mss_full_backtest import CACHE, run_full  # noqa: E402
from mss_timeframes import resample  # noqa: E402
from mss_exit_families import VARIANTS, agg, next_asia, sim  # noqa: E402

NY = ZoneInfo("America/New_York")
TFS = [5, 15, 30, 60]


def q(v, p):
    s = sorted(v)
    return s[min(len(s) - 1, int(p * len(s)))]


def main() -> int:
    raw = {}
    for sym in SYMS:
        path = os.path.join(CACHE, f"{sym}.json")
        if os.path.exists(path):
            raw[sym] = json.load(open(path))

    print("TF seçimi 5m sonuçları görüldükten SONRA açıldı → post-hoc; "
          "pozitif hücre çıkarsa bile forward test şart.\n")

    for mins in TFS:
        trades, todo = [], []
        sk_r0 = sk_edge = sk_trunc = 0
        for sym, bars5 in raw.items():
            bars = resample(bars5, mins)
            hrs = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY).hour
                   for b in bars]
            for tr in run_full(sym, bars):
                trades.append(tr)
                R = abs(tr["entry"] - tr["sl"])
                if R <= 0:
                    sk_r0 += 1
                    continue
                if tr["tag"] == "eod" and tr["i_out"] == tr["i_in"]:
                    sk_edge += 1          # filled AT the Asia-open bar; engine can't sim
                    continue
                j = next_asia(bars, hrs, tr["i_in"])
                if j is None:
                    sk_trunc += 1
                    continue
                todo.append((tr["t_out"], bars, tr["i_in"], j, tr["dir"], tr["entry"],
                             tr["sl"], tr["tp"], R, tr))
        trades.sort(key=lambda t: t["t_out"])
        todo.sort(key=lambda x: x[0])

        ok = [t for t in trades if t["mfe_R"] is not None]
        rb = [t["R_bps"] for t in ok]
        med_r = st.median(rb)
        mfn_b = [t["mfe_R"] * t["R_bps"] for t in ok if t["mfe_nostop_R"] is not None]
        # no-exit excursions in bps, computed exactly:
        mfn = [t["mfe_nostop_R"] for t in ok]
        man = [t["mae_nostop_R"] for t in ok]
        mfn_bps = [t["mfe_nostop_R"] * t["R_bps"] for t in ok]
        man_bps = [t["mae_nostop_R"] * t["R_bps"] for t in ok]
        mfi = [t["mfe_R"] for t in ok]
        mai = [t["mae_R"] for t in ok]
        surv = sum(1 for t in ok if t["mae_nostop_R"] > -1.0) / len(ok)
        resc = sum(1 for t in ok if t["mae_nostop_R"] <= -1.0
                   and t["mfe_nostop_R"] >= 1.0) / len(ok)
        sym_ratio = st.mean(mfn_bps) / abs(st.mean(man_bps)) if st.mean(man_bps) else 0
        net = agg([t["ret"] for t in ok]) if len(ok) >= 2 else None   # agg subtracts FEE_RT

        print("=" * 92)
        print(f"== {mins}m ==  n={len(ok)}  (R==0:{sk_r0} asia-edge:{sk_edge} "
              f"kesik:{sk_trunc} sim dışı)")
        print(f"  yapısal R: med {med_r:.1f}bps (p25 {q(rb,.25):.1f} p75 {q(rb,.75):.1f})"
              f"   → fee/medR = {10/med_r:.2f}R")
        print(f"  in-trade  MFE med {st.median(mfi):+.2f}R  MAE med {st.median(mai):+.2f}R")
        print(f"  no-exit   MFE med {st.median(mfn):+.2f}R ({st.median(mfn_bps):+.1f}bps)"
              f"   MAE med {st.median(man):+.2f}R ({st.median(man_bps):+.1f}bps)")
        print(f"  simetri (ort MFE_bps / |ort MAE_bps|): {sym_ratio:.2f}"
              f"   |  −1R'a hiç değmeyen: {100*surv:.0f}%  |  stop-sonrası-1R+: {100*resc:.0f}%")
        if net:
            print(f"  net @10bps: {net['mean']:+.1f}bps  PF {net['pf']:.2f}  t={net['t']:+.2f}")

        # ---- exit families, same pre-registered variants ----
        bad = sum(1 for (_t, b, i0, j, d, e, sl, tp, R, rec) in todo
                  if sim(b, i0, j, d, e, sl, tp, R, "baseline")[1] != rec["tag"]
                  or abs(sim(b, i0, j, d, e, sl, tp, R, "baseline")[0] - rec["ret"]) > 1e-12)
        print(f"  motor: baseline {len(todo)-bad}/{len(todo)} birebir"
              + ("" if bad == 0 else "  <-- SAPMA! sonuçlara güvenme"))
        mid = len(todo) // 2
        print("  {:9s} {:>28s}   {:>28s}".format("varyant", "İLK yarı", "İKİNCİ yarı"))
        for v in VARIANTS:
            xs = [sim(b, i0, j, d, e, sl, tp, R, v)[0]
                  for (_t, b, i0, j, d, e, sl, tp, R, _r) in todo]
            a, bb = agg(xs[:mid]), agg(xs[mid:])
            fa = ("{:+6.1f}bps PF {:4.2f} t={:+5.2f}".format(a["mean"], a["pf"], a["t"])
                  if a else "n<2")
            fb = ("{:+6.1f}bps PF {:4.2f} t={:+5.2f}".format(bb["mean"], bb["pf"], bb["t"])
                  if bb else "n<2")
            print("  {:9s} {:>28s}   {:>28s}".format(v, fa, fb))
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
