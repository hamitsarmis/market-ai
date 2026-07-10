"""The live bot's rule, applied across a declared universe, with a derived threshold.

The bot (`pump_detector/xau/news_bot.py`) follows any one-second move >= 0.2% inside the
CPI/FOMC/NFP release minute. On XAGUSDT that fired 6 times in 38 releases and made +6.47%
net (PF 7.54) — but n=6, and t=2.41 against a df=5 critical value of 2.571, so it is not
distinguishable from zero. On XAUUSDT the same 0.2% fired ONCE in 42 releases.

That asymmetry is not gold being different. It is the threshold being mis-scaled:

    1-second volatility, measured in calm hours
      XAGUSDT  1.27 bps  ->  0.2% is 15.7 sigma
      XAUUSDT  0.34 bps  ->  0.2% is 58.4 sigma      (never fires, by construction)

So the threshold is not a free parameter to sweep — sweeping it per asset is fitting, and
fitting is what produced every false positive in this repo. It is DERIVED: take the z-score
the live bot already implies on XAG (~16 sigma) and apply that same z to every asset, using
each asset's own calm-hour 1s volatility. Nothing is chosen by looking at returns.

Three things are measured, and the third is the one that can kill it:

  1. Per-symbol results across a universe fixed by rule (every COMMODITY perp Binance
     lists, plus the most liquid crypto perps by 24h volume). Every name is reported,
     because a rule that works on the symbol that inspired it is a story about that symbol.

  2. The aggregate: n, net, PF, and a t-statistic against the correct df.

  3. PLACEBO. The same rule, same symbols, same days — but at a random minute that is NOT
     a release minute. If the placebo pays the same, the release context contributes
     nothing and this is just a volatility harvest that could be run any time. If the
     placebo is flat and the releases pay, the context is the signal.

Decision rule, fixed before the numbers are seen:
    >= 2/3 of names net-positive AND aggregate |t| > 2  ->  worth a live forward test
    anything less                                        ->  not yet evidence

    python research/impulse_multi.py
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from straddle_release import CACHE  # noqa: E402

FAPI = "https://fapi.binance.com/fapi/v1"
TRADE_CACHE = os.path.join(os.path.dirname(__file__), ".cache_impulse_secs.json")

Z = 16.0                # the z-score the live bot already implies on XAG. Not swept.
TP, SL, HOLD = 0.020, 0.010, 60
WINDOW_SECS = 60
FEE_SIDE = 0.0005
HALF_SPREAD = 0.0002    # crossing the book on entry and exit
COST = 2 * FEE_SIDE + 2 * HALF_SPREAD

N_CRYPTO = 10           # most liquid crypto perps by 24h quote volume
CALM_HOURS_UTC = [3, 10, 21]   # away from 13:30 / 18:00-19:00 UTC release windows


def _get(c, path, params, tries=4):
    for i in range(tries):
        try:
            r = c.get(f"{FAPI}/{path}", params=params, timeout=25)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (418, 429):
                time.sleep(2.0 * (i + 1))
                continue
            return None
        except Exception:
            time.sleep(1.5 * (i + 1))
    return None


def universe(c) -> tuple[list[str], list[str]]:
    """Declared by rule: every COMMODITY perp, plus the top-N crypto by 24h quote volume."""
    info = _get(c, "exchangeInfo", {})
    live = {s["symbol"]: s for s in info["symbols"] if s["status"] == "TRADING"}
    commodity = sorted(s for s, v in live.items() if v.get("underlyingType") == "COMMODITY")
    tick = _get(c, "ticker/24hr", {})
    crypto = [t["symbol"] for t in sorted(tick, key=lambda x: -float(x["quoteVolume"]))
              if t["symbol"] in live
              and live[t["symbol"]].get("underlyingType") not in ("COMMODITY", "EQUITY")
              and t["symbol"].endswith("USDT")][:N_CRYPTO]
    return commodity, crypto


def onboard(c, sym) -> datetime:
    info = _get(c, "exchangeInfo", {})
    for s in info["symbols"]:
        if s["symbol"] == sym:
            return datetime.fromtimestamp(s["onboardDate"] / 1000, timezone.utc)
    return datetime(2030, 1, 1, tzinfo=timezone.utc)


def sec_closes(c, sym, t0: datetime, secs: int) -> dict[int, float]:
    """Last trade print in each epoch-second — what the bot's bookTicker stream sees."""
    out, start = {}, int(t0.timestamp() * 1000)
    end = start + secs * 1000
    while start < end:
        page = _get(c, "aggTrades", {"symbol": sym, "startTime": start,
                                     "endTime": min(start + 60_000, end), "limit": 1000})
        if not isinstance(page, list) or not page:
            start += 60_000
            continue
        for t in page:
            out[t["T"] // 1000] = float(t["p"])
        start = (page[-1]["T"] + 1) if len(page) == 1000 else start + 60_000
    return out


def calm_vol(c, sym, days: list[datetime]) -> float | None:
    """1-second return std in calm hours. Never looks at a release window, so the
    threshold cannot be tuned to the outcome."""
    rets = []
    for d in days:
        for h in CALM_HOURS_UTC:
            sc = sec_closes(c, sym, d.replace(hour=h, minute=0, second=0, microsecond=0), 600)
            ks = sorted(sc)
            rets += [sc[s] / sc[s - 1] - 1 for s in ks if s - 1 in sc and sc[s - 1] > 0]
    return st.pstdev(rets) if len(rets) > 200 else None


def run_window(sc: dict[int, float], t0_sec: int, trigger: float) -> dict | None:
    secs = sorted(s for s in sc if t0_sec <= s < t0_sec + WINDOW_SECS)
    entry = direction = entry_sec = None
    for s in secs:
        c1, c0 = sc.get(s), sc.get(s - 1)
        if c1 is None or c0 is None or c0 <= 0:
            continue
        move = c1 / c0 - 1.0
        if abs(move) >= trigger:
            direction, entry, entry_sec = (1 if move > 0 else -1), c1, s
            break
    if entry is None:
        return None
    for s in range(entry_sec + 1, entry_sec + HOLD + 1):
        p = sc.get(s)
        if p is None:
            continue
        r = direction * (p - entry) / entry
        if r <= -SL:
            return {"ret": -SL, "tag": "sl"}
        if r >= TP:
            return {"ret": TP, "tag": "tp"}
    last = next((sc[s] for s in range(entry_sec + HOLD, entry_sec, -1) if s in sc), entry)
    return {"ret": direction * (last - entry) / entry, "tag": "hold"}


def agg(nets: list[float]) -> dict:
    n = len(nets)
    if n == 0:
        return {"n": 0}
    w = [x for x in nets if x > 0]
    gl = -sum(x for x in nets if x < 0)
    sd = st.stdev(nets) if n > 1 else 0.0
    return {"n": n, "net": sum(nets), "win": len(w) / n,
            "pf": (sum(w) / gl) if gl > 0 else float("inf"),
            "t": (st.mean(nets) / (sd / math.sqrt(n))) if sd else 0.0}


def crit_t(df: int) -> float:
    """Two-tailed 5% critical value. A flat >2 rule over-claims at small n."""
    table = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31,
             9: 2.26, 10: 2.23, 12: 2.18, 15: 2.13, 20: 2.09, 25: 2.06, 30: 2.04,
             40: 2.02, 60: 2.00}
    for k in sorted(table):
        if df <= k:
            return table[k]
    return 1.96


def line(label, s):
    if not s or s["n"] == 0:
        return f"  {label:12s} n=0"
    pf = "inf" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    return (f"  {label:12s} n={s['n']:<3d} net {100*s['net']:+7.2f}%  "
            f"win {100*s['win']:3.0f}%  PF {pf:>5s}  t={s['t']:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-symbols", type=int, default=16)
    a = ap.parse_args()
    random.seed(20260710)   # fixed: the placebo minutes must be reproducible

    rel = json.load(open(CACHE))
    releases = sorted((k, datetime.fromisoformat(v.replace("Z", "+00:00")))
                      for k, v in rel.items())

    with httpx.Client() as c:
        commodity, crypto = universe(c)
        syms = (commodity + crypto)[: a.max_symbols]
        print(f"universe (declared by rule, not by result):")
        print(f"  COMMODITY perps : {commodity}")
        print(f"  top-{N_CRYPTO} crypto : {crypto}\n")

        cal_days = [datetime(2026, 6, 15, tzinfo=timezone.utc),
                    datetime(2026, 6, 22, tzinfo=timezone.utc),
                    datetime(2026, 6, 29, tzinfo=timezone.utc)]

        results, placebo = defaultdict(list), defaultdict(list)
        thresholds = {}
        for sym in syms:
            v = calm_vol(c, sym, cal_days)
            if not v:
                print(f"{sym}: no calm-hour data, skipped", file=sys.stderr)
                continue
            trig = Z * v
            thresholds[sym] = trig
            ob = onboard(c, sym)
            usable = [(k, t) for k, t in releases if t >= ob]
            print(f"{sym:12s} 1s vol {1e4*v:5.2f}bps → trigger {100*trig:.4f}%  "
                  f"({len(usable)} releases since {ob:%Y-%m})", file=sys.stderr)
            if len(usable) < 5:
                continue

            for k, t0 in usable:
                t0m = t0.replace(second=0, microsecond=0)
                sc = sec_closes(c, sym, t0m - timedelta(seconds=2), WINDOW_SECS + HOLD + 5)
                if len(sc) >= 30:
                    r = run_window(sc, int(t0m.timestamp()), trig)
                    if r:
                        results[sym].append(r["ret"] - COST)

                # PLACEBO: same day, a random minute far from any release window
                ph = random.choice([2, 4, 6, 9, 11, 20, 22])
                pt = t0m.replace(hour=ph, minute=random.randrange(0, 55))
                scp = sec_closes(c, sym, pt - timedelta(seconds=2), WINDOW_SECS + HOLD + 5)
                if len(scp) >= 30:
                    rp = run_window(scp, int(pt.timestamp()), trig)
                    if rp:
                        placebo[sym].append(rp["ret"] - COST)

    print("\n" + "=" * 72)
    print("PER SYMBOL — release minute (every name reported)")
    print(f"  {'symbol':12s} {'n':>4s} {'net':>9s} {'win':>6s} {'PF':>7s} {'t':>7s}")
    npos = 0
    for sym in sorted(results, key=lambda s: -sum(results[s])):
        s = agg(results[sym])
        pf = "inf" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
        npos += s["net"] > 0
        print(f"  {sym:12s} {s['n']:>4d} {100*s['net']:>+8.2f}% {100*s['win']:>5.0f}% "
              f"{pf:>7s} {s['t']:>+7.2f}")

    all_rel = [x for v in results.values() for x in v]
    all_pla = [x for v in placebo.values() for x in v]
    print("\nAGGREGATE")
    sr, sp = agg(all_rel), agg(all_pla)
    print(line("release", sr))
    print(line("PLACEBO", sp))
    if sr["n"] > 1:
        cv = crit_t(sr["n"] - 1)
        print(f"\n  df={sr['n']-1}, two-tailed 5% critical t = {cv:.2f}")
        print(f"  |t|={abs(sr['t']):.2f} → "
              f"{'SIGNIFICANT' if abs(sr['t']) > cv else 'NOT distinguishable from zero'}")
    if sr["n"] and sp["n"]:
        print(f"  release − placebo, per trade: "
              f"{1e4*(st.mean(all_rel) - st.mean(all_pla)):+.1f}bps "
              f"(if ~0, the release context adds nothing)")

    print("\nDECISION RULE (fixed before seeing these numbers)")
    frac = npos / len(results) if results else 0
    ok_names = frac >= 2 / 3
    ok_t = sr["n"] > 1 and abs(sr["t"]) > crit_t(sr["n"] - 1)
    print(f"  >= 2/3 of names positive : {npos}/{len(results)} = {100*frac:.0f}%  "
          f"{'PASS' if ok_names else 'FAIL'}")
    print(f"  aggregate |t| > critical : {'PASS' if ok_t else 'FAIL'}")
    print(f"  → {'WORTH A LIVE FORWARD TEST' if (ok_names and ok_t) else 'NOT YET EVIDENCE'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
