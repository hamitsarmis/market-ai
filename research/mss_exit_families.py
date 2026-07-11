"""Can exit engineering extract anything from the MSS trades' MFE/MAE structure?

Honest prior, stated before running: the entry has no directional information
(gross +2.1bps, t=+0.47 over all 311 trades), and by optional stopping no exit
rule manufactures positive expectation from a driftless path — exits can only
harvest PATH structure if it exists. The no-exit MFE/MAE medians (+1.29R/−1.23R)
are nearly symmetric, so the expectation is failure; this measures it properly.

PRE-REGISTERED variants (fixed before the first run; 8 non-baseline → Bonferroni
z≈2.73 at 5%): the three exit families the MFE/MAE data pointed at and which the
earlier TP/SL grid (20 cells, dead) and entry-filter sweep (12, dead) did NOT try:
  T6/T12/T24 : time-stop — exit at bar close if closed-bar MFE < 0.25R after
               6/12/24 bars (30m/1h/2h). Motivated by the 10 zero-MFE trades
               averaging −42bps.
  BE05/BE10  : stop to breakeven once closed-bar MFE ≥ 0.5R / 1.0R (winners'
               in-trade MAE median is only −0.30R).
  TR10/TR15  : trail the stop 1.0R / 1.5R behind the closed-bar favorable
               extreme (no-exit MFE p75 = +3.38R fat tail).
  GU         : give-up — exit at close if the bar CLOSES ≤ −0.5R before any
               closed-bar MFE ≥ 0.25R (instant-offside cohort).

Anti-lookahead conventions (the trap that bit this repo 3 times): all rule state
(MFE counters, BE arming, trail level) updates ONLY from closed bars and takes
effect the NEXT bar; intra-bar SL/TP checks use the stop as it stood at the bar's
open; SL beats TP on a same-bar tie; time/give-up exits fill at the bar's close.
Original SL (sweep extreme) and TP (session far side) stay active in every
variant; BE/TR only ever tighten the stop.

Simplification, stated: each trade's path is simulated independently to its own
EOD (one-position-at-a-time slot interactions from earlier exits are ignored —
an earlier exit could admit a new trade in the live strategy; standard for a
kill-or-keep answer).

Signal set: run_full() on the full-history cache (the set proven trade-for-trade
identical to the canonical port). Trades with structural R == 0 or a truncated
path are excluded and counted. BASELINE is re-simulated in this engine and
asserted to reproduce every recorded exit — if that assert fails, the engine is
wrong, not the data.

Protocol: fit = best net mean on the FIRST half (chronological, pooled);
eval = that single variant's second half, reported with the full table of both
halves because a lone green cell in red is noise.

    python research/mss_exit_families.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import FEE_RT, SYMS  # noqa: E402
from mss_full_backtest import CACHE, run_full  # noqa: E402

MFE_FLOOR = 0.25          # R; "hasn't worked yet" threshold for T*/GU
VARIANTS = ["baseline", "T6", "T12", "T24", "BE05", "BE10", "TR10", "TR15", "GU"]
BONF_Z = 2.73             # 8 comparisons at 5%


def next_asia(bars, hrs, i0):
    """Index of the first Asia-open bar strictly after i0 (gapless data)."""
    for j in range(i0 + 1, len(bars)):
        if hrs[j] >= 20 and hrs[j - 1] < 20:
            return j
    return None


def sim(bars, i0, j_eod, d, e, sl0, tp, R, variant):
    """One trade, one variant. Returns (ret_fraction_gross, tag)."""
    sl = sl0
    mfe_closed = 0.0          # best favorable excursion over CLOSED bars, in R
    peak_px = None            # favorable extreme over closed bars (price)
    for k, i in enumerate(range(i0, j_eod), start=1):
        _, o, h, l, c = bars[i]
        # intra-bar exits against the stop as it stood at this bar's OPEN
        if (l <= sl) if d > 0 else (h >= sl):
            return d * (sl - e) / e, "sl"
        if (h >= tp) if d > 0 else (l <= tp):
            return d * (tp - e) / e, "tp"
        # bar has now CLOSED: update state, apply close-based rules
        fav = (h if d > 0 else l)
        mfe_closed = max(mfe_closed, d * (fav - e) / R)
        peak_px = fav if peak_px is None else (max(peak_px, fav) if d > 0 else min(peak_px, fav))
        if variant in ("T6", "T12", "T24"):
            kmax = {"T6": 6, "T12": 12, "T24": 24}[variant]
            if k >= kmax and mfe_closed < MFE_FLOOR:
                return d * (c - e) / e, "time"
        elif variant == "GU":
            if mfe_closed < MFE_FLOOR and d * (c - e) / R <= -0.5:
                return d * (c - e) / e, "giveup"
        elif variant in ("BE05", "BE10"):
            if mfe_closed >= (0.5 if variant == "BE05" else 1.0):
                sl = max(sl, e) if d > 0 else min(sl, e)
        elif variant in ("TR10", "TR15"):
            trail = (1.0 if variant == "TR10" else 1.5) * R
            new = peak_px - d * trail
            sl = max(sl, new) if d > 0 else min(sl, new)
    return d * (bars[j_eod][1] - e) / e, "eod"     # flatten at Asia open


def agg(xs):
    net = [x - FEE_RT for x in xs]
    m = len(net)
    if m < 2:
        return None
    sd = st.stdev(net)
    w = [x for x in net if x > 0]
    lo = [-x for x in net if x < 0]
    return {"n": m, "mean": 1e4 * st.mean(net), "tot": 100 * sum(net),
            "pf": sum(w) / sum(lo) if lo else float("inf"), "win": len(w) / m,
            "t": st.mean(net) / (sd / math.sqrt(m)) if sd else 0.0}


def main() -> int:
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    NY = ZoneInfo("America/New_York")

    todo = []          # (t_out_for_sort, bars, i0, j_eod, d, e, sl, tp, R, recorded)
    skipped_r0 = skipped_trunc = 0
    for sym in SYMS:
        path = os.path.join(CACHE, f"{sym}.json")
        if not os.path.exists(path):
            continue
        bars = json.load(open(path))
        hrs = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY).hour
               for b in bars]
        for tr in run_full(sym, bars):
            R = abs(tr["entry"] - tr["sl"])
            if R <= 0:
                skipped_r0 += 1
                continue
            j = next_asia(bars, hrs, tr["i_in"])
            if j is None:
                skipped_trunc += 1
                continue
            assert not (tr["tag"] == "eod" and tr["i_out"] == tr["i_in"]), \
                "entry-at-Asia-open edge present; engine can't sim it"
            todo.append((tr["t_out"], bars, tr["i_in"], j, tr["dir"], tr["entry"],
                         tr["sl"], tr["tp"], R, tr))
    todo.sort(key=lambda x: x[0])
    print(f"{len(todo)} trade simüle edilecek (R==0: {skipped_r0}, "
          f"kesik yol: {skipped_trunc} hariç)\n")

    # ---- engine sanity: baseline must reproduce every recorded exit ----
    bad = 0
    for (_t, bars, i0, j, d, e, sl, tp, R, rec) in todo:
        ret, tag = sim(bars, i0, j, d, e, sl, tp, R, "baseline")
        if tag != rec["tag"] or abs(ret - rec["ret"]) > 1e-12:
            bad += 1
    print(f"motor kontrolü: baseline {len(todo)-bad}/{len(todo)} kayıtlı çıkışı "
          f"birebir üretti" + ("" if bad == 0 else f"  <-- {bad} SAPMA, MOTOR HATALI"))
    if bad:
        return 1

    results = {v: [sim(bars, i0, j, d, e, sl, tp, R, v)[0]
                   for (_t, bars, i0, j, d, e, sl, tp, R, _r) in todo]
               for v in VARIANTS}

    mid = len(todo) // 2
    print(f"\nfee {1e4*FEE_RT:.0f}bps RT | İLK yarı = fit, İKİNCİ yarı = test | "
          f"8 karşılaştırma → Bonferroni t≈{BONF_Z}")
    print("  {:9s} {:>30s}   {:>30s}".format("varyant", "İLK yarı", "İKİNCİ yarı"))
    best_v, best_mean = None, -1e9
    for v in VARIANTS:
        a, b = agg(results[v][:mid]), agg(results[v][mid:])
        fa = "n={:<3d} {:+6.1f}bps PF {:4.2f} t={:+5.2f}".format(
            a["n"], a["mean"], a["pf"], a["t"])
        fb = "n={:<3d} {:+6.1f}bps PF {:4.2f} t={:+5.2f}".format(
            b["n"], b["mean"], b["pf"], b["t"])
        mark = ""
        if v != "baseline" and a["mean"] > best_mean:
            best_v, best_mean = v, a["mean"]
        print("  {:9s} {:>30s}   {:>30s} {}".format(v, fa, fb, mark))
    b = agg(results[best_v][mid:])
    print(f"\n  ilk yarının en iyisi: {best_v} ({best_mean:+.1f}bps)")
    # The fit/eval split already pays the selection cost: the single held-out test
    # needs only t>1.96. BONF_Z stays as the bar for reading the FULL second-half
    # table (audit finding: applying it to the pre-selected variant double-charges).
    print(f"  İKİNCİ YARIDA: {b['mean']:+.1f}bps  PF {b['pf']:.2f}  t={b['t']:+.2f}"
          f"   → geçerli sayılması için t>1.96 VE ilk yarı pozitif gerekir")
    verdict = best_mean > 0 and b["t"] > 1.96
    print(f"  SONUÇ: {'GEÇTİ' if verdict else 'GEÇEMEDİ'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
