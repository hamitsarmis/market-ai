"""The impulse rule on commodities, with the three flaws of `impulse_multi.py` fixed.

That run produced: XAGUSDT +7.46% (PF inf, n=5), XAUUSDT +2.65% (PF 4.79, n=10), and every
crypto name negative (ETHUSDT t=-2.39). Aggregate failed both decision rules. But it had
three defects, and all three flattered the commodities:

  1. LOOKAHEAD. The 16-sigma threshold was calibrated on three days in June 2026, then
     applied to releases starting January 2026. Future volatility set a past threshold.
     -> Fixed: for each release, sigma comes from the 20 days BEFORE it, never after.

  2. UNIVERSE BY SNAPSHOT. "Top 10 crypto by 24h volume" was read on the last day of the
     test, so whatever pumped that week entered the universe (EVAAUSDT, LABUSDT). That is
     selection on the outcome — the same error as picking AMD because it had moved.
     -> Fixed: the universe is every COMMODITY perp Binance lists. All of them, no ranking.

  3. BROKEN PLACEBO. The control drew random hours, where a 16-sigma one-second move almost
     never occurs, so it collected n=5 and could not be compared to anything.
     -> Fixed: the placebo is the SAME clock minute on days with NO release. Same
        time-of-day, same session liquidity, same threshold. The only thing removed is the
        macro print. If the placebo pays too, the release context is worth nothing and this
        is a volatility harvest that could run at any hour.

Rolling sigma, cheaply: measuring 1-second volatility over a 20-day trailing window for
every release would need thousands of aggTrades pages. Instead the ratio k = sigma_1s /
sigma_1m is measured once per symbol from sample days (it is a microstructure constant, not
a market view), and the trailing 1-minute volatility — one klines call per 1000 minutes —
is tracked daily. sigma_1s(t) = k * sigma_1m(trailing 20d). The approximation is stated,
not hidden; k is re-reported per symbol so it can be checked.

Z = 16 is NOT swept. It is the z-score the live bot's 0.2% already implies on XAG.

Decision rule, fixed before the numbers:
    release beats placebo by a margin that survives its own t-test, AND
    >= 3/4 of the commodity names are net-positive
  Otherwise: not evidence.

    python research/impulse_commodity.py
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from straddle_release import CACHE  # noqa: E402

FAPI = "https://fapi.binance.com/fapi/v1"
Z = 16.0
TP, SL, HOLD = 0.020, 0.010, 60
WINDOW_SECS = 60
FEE_SIDE = 0.0005
HALF_SPREAD = 0.0002
COST = 2 * FEE_SIDE + 2 * HALF_SPREAD
TRAIL_DAYS = 20
CALM_HOURS = [3, 10, 21]      # away from 12:30/13:30 and 18:00/19:00 UTC prints


def _get(c, path, params, tries=5):
    for i in range(tries):
        try:
            r = c.get(f"{FAPI}/{path}", params=params, timeout=25)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (418, 429):
                time.sleep(2.5 * (i + 1))
                continue
            return None
        except Exception:
            time.sleep(1.5 * (i + 1))
    return None


def commodity_perps(c) -> dict[str, datetime]:
    info = _get(c, "exchangeInfo", {})
    return {s["symbol"]: datetime.fromtimestamp(s["onboardDate"] / 1000, timezone.utc)
            for s in info["symbols"]
            if s["status"] == "TRADING" and s.get("underlyingType") == "COMMODITY"}


def sec_closes(c, sym, t0: datetime, secs: int) -> dict[int, float]:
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


def k_ratio(c, sym, days) -> float | None:
    """sigma_1s / sigma_1m, a microstructure constant. Measured once, on calm hours."""
    s1, m1 = [], []
    for d in days:
        for h in CALM_HOURS[:2]:
            t0 = d.replace(hour=h, minute=0, second=0, microsecond=0)
            sc = sec_closes(c, sym, t0, 600)
            ks = sorted(sc)
            s1 += [sc[s] / sc[s - 1] - 1 for s in ks if s - 1 in sc and sc[s - 1] > 0]
            kl = _get(c, "klines", {"symbol": sym, "interval": "1m",
                                    "startTime": int(t0.timestamp() * 1000), "limit": 10})
            if isinstance(kl, list):
                m1 += [float(k[4]) / float(k[1]) - 1 for k in kl if float(k[1]) > 0]
    if len(s1) < 200 or len(m1) < 15:
        return None
    a, b = st.pstdev(s1), st.pstdev(m1)
    return a / b if b > 0 else None


def daily_1m_vol(c, sym, start: datetime, end: datetime) -> dict[str, float]:
    """Calm-hour 1m volatility per calendar day. One klines call per 1000 minutes."""
    per = defaultdict(list)
    s = int(start.timestamp() * 1000)
    e = int(end.timestamp() * 1000)
    while s < e:
        kl = _get(c, "klines", {"symbol": sym, "interval": "1m", "startTime": s, "limit": 1000})
        if not isinstance(kl, list) or not kl:
            break
        for k in kl:
            t = datetime.fromtimestamp(k[0] / 1000, timezone.utc)
            if t.hour in CALM_HOURS and float(k[1]) > 0:
                per[t.date().isoformat()].append(float(k[4]) / float(k[1]) - 1)
        s = kl[-1][0] + 60_000
    return {d: st.pstdev(v) for d, v in per.items() if len(v) >= 60}


def trailing_sigma(vols: dict[str, float], day: datetime) -> float | None:
    """Median calm-hour 1m vol over the TRAIL_DAYS strictly BEFORE `day`. No lookahead."""
    lo = (day - timedelta(days=TRAIL_DAYS)).date().isoformat()
    hi = day.date().isoformat()
    w = [v for d, v in vols.items() if lo <= d < hi]
    return st.median(w) if len(w) >= 8 else None


def run_window(sc, t0_sec: int, trigger: float):
    secs = sorted(s for s in sc if t0_sec <= s < t0_sec + WINDOW_SECS)
    entry = direction = entry_sec = None
    for s in secs:
        c1, c0 = sc.get(s), sc.get(s - 1)
        if c1 is None or c0 is None or c0 <= 0:
            continue
        mv = c1 / c0 - 1.0
        if abs(mv) >= trigger:
            direction, entry, entry_sec = (1 if mv > 0 else -1), c1, s
            break
    if entry is None:
        return None
    for s in range(entry_sec + 1, entry_sec + HOLD + 1):
        p = sc.get(s)
        if p is None:
            continue
        r = direction * (p - entry) / entry
        if r <= -SL:
            return -SL
        if r >= TP:
            return TP
    last = next((sc[s] for s in range(entry_sec + HOLD, entry_sec, -1) if s in sc), entry)
    return direction * (last - entry) / entry


def agg(nets):
    n = len(nets)
    if n == 0:
        return {"n": 0}
    w = [x for x in nets if x > 0]
    gl = -sum(x for x in nets if x < 0)
    sd = st.stdev(nets) if n > 1 else 0.0
    return {"n": n, "net": sum(nets), "win": len(w) / n,
            "pf": (sum(w) / gl) if gl > 0 else float("inf"),
            "mean": st.mean(nets), "sd": sd,
            "t": (st.mean(nets) / (sd / math.sqrt(n))) if sd else 0.0}


def crit_t(df):
    tbl = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 8: 2.31, 10: 2.23,
           15: 2.13, 20: 2.09, 30: 2.04, 60: 2.00}
    for k in sorted(tbl):
        if df <= k:
            return tbl[k]
    return 1.96


def show(lbl, s):
    if not s or s["n"] == 0:
        return f"  {lbl:10s} n=0"
    pf = "inf" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    return (f"  {lbl:10s} n={s['n']:<3d} net {100*s['net']:+7.2f}%  win {100*s['win']:3.0f}%  "
            f"PF {pf:>5s}  {1e4*s['mean']:+6.1f}bps/trade  t={s['t']:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.parse_args()

    rel = json.load(open(CACHE))
    releases = sorted((k, datetime.fromisoformat(v.replace("Z", "+00:00")))
                      for k, v in rel.items())
    rel_days = {t.date() for _k, t in releases}

    with httpx.Client() as c:
        perps = commodity_perps(c)
        print(f"universe = every COMMODITY perp: {sorted(perps)}\n")
        sample = [datetime(2026, 6, 15, tzinfo=timezone.utc),
                  datetime(2026, 6, 22, tzinfo=timezone.utc)]

        res, pla = defaultdict(list), defaultdict(list)
        fired = defaultdict(lambda: [0, 0])   # [release_fires, placebo_fires]
        tried = defaultdict(lambda: [0, 0])

        for sym, ob in sorted(perps.items()):
            k = k_ratio(c, sym, sample)
            if not k:
                print(f"{sym}: no k ratio, skipped", file=sys.stderr)
                continue
            vols = daily_1m_vol(c, sym, ob, datetime.now(timezone.utc))
            usable = [(kk, t) for kk, t in releases if t >= ob + timedelta(days=TRAIL_DAYS + 2)]
            print(f"{sym:12s} k=sigma1s/sigma1m={k:.3f}  {len(vols)} vol-days  "
                  f"{len(usable)} usable releases", file=sys.stderr)
            if len(usable) < 5:
                continue

            for kk, t0 in usable:
                sig1m = trailing_sigma(vols, t0)
                if not sig1m:
                    continue
                trig = Z * k * sig1m          # threshold from the PAST only

                t0m = t0.replace(second=0, microsecond=0)
                tried[sym][0] += 1
                sc = sec_closes(c, sym, t0m - timedelta(seconds=2), WINDOW_SECS + HOLD + 5)
                if len(sc) >= 30:
                    r = run_window(sc, int(t0m.timestamp()), trig)
                    if r is not None:
                        fired[sym][0] += 1
                        res[sym].append(r - COST)

                # PLACEBO: same clock minute, nearest day with NO release
                for back in range(1, 8):
                    pd = t0m - timedelta(days=back)
                    if pd.date() not in rel_days and pd.weekday() < 5:
                        break
                else:
                    continue
                tried[sym][1] += 1
                scp = sec_closes(c, sym, pd - timedelta(seconds=2), WINDOW_SECS + HOLD + 5)
                if len(scp) >= 30:
                    rp = run_window(scp, int(pd.timestamp()), trig)
                    if rp is not None:
                        fired[sym][1] += 1
                        pla[sym].append(rp - COST)

    print("\n" + "=" * 78)
    print("PER SYMBOL — rolling threshold from the 20 days BEFORE each release")
    print(f"  {'symbol':12s} {'fire':>10s} {'n':>4s} {'net':>9s} {'win':>6s} {'PF':>7s} {'t':>7s}")
    npos = 0
    for sym in sorted(res, key=lambda s: -sum(res[s])):
        s = agg(res[sym])
        pf = "inf" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
        npos += s["net"] > 0
        fr = f"{fired[sym][0]}/{tried[sym][0]}"
        print(f"  {sym:12s} {fr:>10s} {s['n']:>4d} {100*s['net']:>+8.2f}% "
              f"{100*s['win']:>5.0f}% {pf:>7s} {s['t']:>+7.2f}")

    all_r = [x for v in res.values() for x in v]
    all_p = [x for v in pla.values() for x in v]
    sr, sp = agg(all_r), agg(all_p)
    print("\nAGGREGATE")
    print(show("release", sr))
    print(show("PLACEBO", sp))

    tf = sum(f[0] for f in fired.values()), sum(t[0] for t in tried.values())
    pf_ = sum(f[1] for f in fired.values()), sum(t[1] for t in tried.values())
    print(f"\n  trigger fires: release {tf[0]}/{tf[1]}  vs  placebo {pf_[0]}/{pf_[1]}"
          f"   (if similar, the release minute is not special)")

    ok_t = ok_diff = False
    if sr["n"] > 1:
        cv = crit_t(sr["n"] - 1)
        ok_t = abs(sr["t"]) > cv and sr["net"] > 0
        print(f"  release |t|={abs(sr['t']):.2f} vs critical {cv:.2f} → "
              f"{'significant' if abs(sr['t']) > cv else 'NOT distinguishable from zero'}")
    if sr["n"] > 1 and sp["n"] > 1:
        # Welch: is release genuinely different from its own control?
        se = math.sqrt(sr["sd"] ** 2 / sr["n"] + sp["sd"] ** 2 / sp["n"])
        tw = (sr["mean"] - sp["mean"]) / se if se else 0.0
        ok_diff = tw > 2.0
        print(f"  release − placebo = {1e4*(sr['mean']-sp['mean']):+.1f}bps/trade, "
              f"Welch t={tw:+.2f} → {'the context adds something' if tw > 2 else 'context adds nothing measurable'}")

    print("\nDECISION RULE (fixed before the numbers)")
    frac = npos / len(res) if res else 0
    print(f"  >= 3/4 of commodity names positive : {npos}/{len(res)} "
          f"{'PASS' if frac >= 0.75 else 'FAIL'}")
    print(f"  release significantly beats placebo: {'PASS' if ok_diff else 'FAIL'}")
    print(f"  → {'WORTH A LIVE FORWARD TEST' if (frac >= 0.75 and ok_diff) else 'NOT EVIDENCE'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
