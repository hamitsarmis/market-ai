"""Is the XAU cell real, or is it the one that got lucky?

BOS Trend Continuation on its default settings gave XAUUSDT net +21.4bps/trade
(PF 2.10, t=+1.63) on 44 trades over seven months — and BTCUSDT, on 623 trades over
6.8 years, gave net -7.9bps (PF 0.85). One positive cell out of eight, on the
smallest sample, is exactly what noise looks like.

The cheapest and most damning test available: run the SAME machine, unchanged, on the
seven sibling commodity perps this project already has cached — XAG, XPT, XPD, CL, BZ,
COPPER, NATGAS. None of them was chosen after seeing a result; they are simply the
rest of the family, and the MSS work already fetched them. If the edge is a property
of the strategy it should show up across the family. If XAU is alone, it is a coin
that came up heads.

Also reported, because a small n hides everything:
  - split-half on each symbol (fit nothing, just look at whether the second half of
    the trades knows anything about the first),
  - the biggest single winner's share of the total (one trade carrying a strategy is
    not a strategy),
  - a pooled family number with a DAY-CLUSTERED t.

    backend-core/.venv/bin/python research/bos_family.py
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
from bos_continuation import FEE_RT, line, run, stats  # noqa: E402

MSS_CACHE = os.path.join(os.path.dirname(__file__), "data", "crypto_5m_full")
BOS_CACHE = os.path.join(os.path.dirname(__file__), "data", "bos_5m")
FAMILY = ["XAUUSDT", "XAGUSDT", "XPTUSDT", "XPDUSDT", "CLUSDT", "BZUSDT",
          "COPPERUSDT", "NATGASUSDT"]
OTHER = ["BTCUSDT"]


def load(sym: str) -> list[list]:
    for c in (BOS_CACHE, MSS_CACHE):
        p = os.path.join(c, f"{sym}.json")
        if os.path.exists(p):
            b = json.load(open(p))
            return [[x[0], x[1], x[2], x[3], x[4]] for x in b]
    return []


def clustered_t(tr: list[dict], fee: float) -> tuple[float, int]:
    by_day: dict = defaultdict(list)
    for t in tr:
        d = datetime.fromtimestamp(t["t_out"] / 1000, timezone.utc).date()
        by_day[d].append(t["ret"] - fee)
    obs = [st.mean(v) for v in by_day.values()]
    if len(obs) < 2 or st.stdev(obs) == 0:
        return 0.0, len(obs)
    return st.mean(obs) / (st.stdev(obs) / math.sqrt(len(obs))), len(obs)


def main() -> int:
    print("=" * 124)
    print("BOS TREND CONTINUATION — AILE TESTI (varsayilan ayarlar: Zone SL, RR1.5, EMA200)")
    print("XAU'nun +21.4bps'i gercek mi, yoksa 8 hucreden sansli olani mi?")
    print("secilmemis kardesler: XAG XPT XPD CL BZ COPPER NATGAS  (MSS calismasindan hazir cache)\n")

    pooled: list[dict] = []
    rows = []
    for sym in FAMILY + OTHER:
        bars = load(sym)
        if len(bars) < 5000:
            print(f"  {sym}: veri yok/yetersiz ({len(bars)} bar)")
            continue
        tr = run(sym, bars, "zone", True)
        g, n = stats(tr, 0.0), stats(tr, FEE_RT)
        if not n:
            print(f"  {sym}: {len(tr)} trade — yetersiz")
            continue
        d0 = datetime.fromtimestamp(bars[0][0] / 1000, timezone.utc).date()
        d1 = datetime.fromtimestamp(bars[-1][0] / 1000, timezone.utc).date()
        rows.append((n["mean_bps"], sym, g, n, tr, d0, d1))
        pooled += tr

    print(f"{'sembol':12s} {'donem':24s} {'n':>4s} {'win':>5s} {'brüt':>9s} {'NET':>9s}"
          f" {'PF':>5s} {'t(net)':>7s} {'Shp/yr':>7s} {'maxDD':>7s}  en buyuk kazanan pay")
    print("-" * 124)
    for mb, sym, g, n, tr, d0, d1 in sorted(rows, reverse=True):
        nets = sorted((t["ret"] - FEE_RT) for t in tr)
        top = nets[-1] / sum(x for x in nets if x > 0) if any(x > 0 for x in nets) else 0
        print(f"{sym:12s} {str(d0)+' → '+str(d1):24s} {n['n']:4d} {100*n['win']:4.0f}%"
              f" {g['mean_bps']:+8.1f} {n['mean_bps']:+8.1f} {n['pf']:5.2f}"
              f" {n['t']:+7.2f} {n['sharpe_ann']:+7.2f} {n['mdd_comp']:6.1f}%"
              f"   {100*top:5.1f}%")

    pos = sum(1 for r in rows if r[0] > 0)
    print(f"\nnet-pozitif sembol: {pos}/{len(rows)}")

    # The control group must NOT contain the symbol on trial. An earlier version
    # pooled XAU into its own control (it excluded only BTC), which diluted the very
    # statistic that was supposed to check XAU independently — and diluted it in the
    # strategy's FAVOUR. Caught by review; the honest pool is the seven siblings.
    comm = [t for t in pooled if t["sym"] not in ("BTCUSDT", "XAUUSDT")]
    if comm:
        comm.sort(key=lambda t: t["t_out"])
        g, n = stats(comm, 0.0), stats(comm, FEE_RT)
        ct, nd = clustered_t(comm, FEE_RT)
        print("\nHAVUZ — 7 SECILMEMIS KARDES (XAU ve BTC HARIC; XAU yargilanan sembol,")
        print("        kendi kontrol grubunun icinde olamaz):")
        print(line("  brüt", g))
        print(line("  net", n))
        print(f"  t GUN-KUMELENMIS (net): {ct:+.2f}  ({nd} gun)   <- inanilacak sayi")

        with_xau = sorted([t for t in pooled if t["sym"] != "BTCUSDT"],
                          key=lambda t: t["t_out"])
        nx = stats(with_xau, FEE_RT)
        cx, _ = clustered_t(with_xau, FEE_RT)
        print(f"  (karsilastirma — XAU havuza KATILSAYDI: net {nx['mean_bps']:+.1f}bps, "
              f"PF {nx['pf']:.2f}, kumelenmis t {cx:+.2f}; yani kazanani kendi kontrolune "
              f"koymak stratejiyi {nx['mean_bps'] - n['mean_bps']:+.1f}bps kayirirdi)")

    # --- XAU'ya yakin bakis: yarilar ve tek trade bagimliligi ---
    xau = [t for t in pooled if t["sym"] == "XAUUSDT"]
    if len(xau) >= 10:
        xau.sort(key=lambda t: t["t_out"])
        mid = len(xau) // 2
        print("\nXAU YAKIN BAKIS:")
        print(line("  ilk yari (net)", stats(xau[:mid], FEE_RT)))
        print(line("  ikinci yari (net)", stats(xau[mid:], FEE_RT)))
        nets = [(t["ret"] - FEE_RT) for t in xau]
        tot = sum(nets)
        srt = sorted(nets, reverse=True)
        print(f"  toplam net: {1e4*tot:+.0f}bps | en iyi trade tek basina: {1e4*srt[0]:+.0f}bps"
              f" (%{100*srt[0]/tot:.0f}) | en iyi 3: {1e4*sum(srt[:3]):+.0f}bps"
              f" (%{100*sum(srt[:3])/tot:.0f})")
        without_top3 = stats([t for t in xau if (t["ret"] - FEE_RT) < srt[2]], FEE_RT)
        print(line("  en iyi 3 trade CIKARILINCA (net)", without_top3))
        by_q: dict = defaultdict(list)
        for t in xau:
            dt = datetime.fromtimestamp(t["t_out"] / 1000, timezone.utc)
            by_q[f"{dt.year}-{dt.month:02d}"].append(t)
        print("  ay bazinda (net):")
        for k in sorted(by_q):
            s = stats(by_q[k], FEE_RT)
            if s:
                print(f"    {k}: n={s['n']:<3d} ort {s['mean_bps']:+8.1f}bps  tot {s['tot_pct']:+6.2f}%")
            else:
                print(f"    {k}: n={len(by_q[k])} (<2)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
