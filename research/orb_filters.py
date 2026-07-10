"""Which days should the ORB strategy sit out? Filters that are knowable at 09:35 ET.

"We don't have to trade every day" is the right instinct and the most dangerous one. Any
strategy is profitable if you keep only the winning days in hindsight. So every filter here
obeys three rules:

  1. KNOWABLE AT ENTRY. Each is computed from information available when the 5-minute
     opening range closes: the OR candle itself, the prior close, the 14-day ATR, and
     SPY's own opening range. Nothing from later in the day.

  2. WALK-FORWARD. The threshold for each filter is chosen on the FIRST half of the trades
     and applied, untouched, to the second half. Only the second half is reported as
     evidence. A filter that only works in-sample is a description of the past.

  3. COUNTED. Trying k filters and keeping the best inflates significance by roughly a
     factor of k. The number tried is printed, and a Bonferroni-adjusted critical value is
     shown next to the raw one. Five filters at p<0.05 each means one false positive is
     more likely than not.

The paper's own filter (Relative Volume) is included as filter zero, because in the S&P 100
its relationship ran BACKWARDS in the unfiltered run: the highest-RelVol quartile had the
worst mean R. That is either a universe difference (the paper's edge lives in small caps
"in play") or a regime difference (2016-2023 vs 2024-2026), and this run cannot tell which.

    python research/orb_filters.py --days 730
"""

from __future__ import annotations

import argparse
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100  # noqa: E402
from intraday_momentum import fetch_bars  # noqa: E402
from orb_replication import ATR_DAYS, daily_stats, sessions, simulate  # noqa: E402
from stocks_feasibility import _headers, _keys  # noqa: E402


def stats(rs):
    n = len(rs)
    if n < 2:
        return None
    sd = st.stdev(rs)
    return {"n": n, "sum": sum(rs), "mean": st.mean(rs),
            "win": sum(1 for x in rs if x > 0) / n,
            "t": st.mean(rs) / (sd / math.sqrt(n)) if sd else 0.0}


def show(lbl, s):
    if not s:
        return f"  {lbl:30s} n<2"
    return (f"  {lbl:30s} n={s['n']:<5d} totR {s['sum']:+8.1f}  meanR {s['mean']:+.3f}  "
            f"win {100*s['win']:3.0f}%  t={s['t']:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--symbols", type=int, default=40)
    a = ap.parse_args()

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    # SPY's own opening range, for the market-alignment filter
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        spy = daily_stats(sessions(fetch_bars(c, "SPY", start, end)))
        spy_dir = {d: (1 if v["or_c"] > v["or_o"] else -1) for d, v in spy.items()}
        print(f"SPY reference: {len(spy_dir)} sessions", file=sys.stderr)

        trades = []
        for sym in SP100[: a.symbols]:
            try:
                ds = daily_stats(sessions(fetch_bars(c, sym, start, end)))
            except Exception as exc:
                print(f"{sym}: {exc}", file=sys.stderr)
                continue
            keys = sorted(ds)
            for i, d in enumerate(keys):
                day = ds[d]
                tr = simulate(day)
                if not tr:
                    continue
                atr = day["atr"]
                prev_c = ds[keys[i - 1]]["c"] if i else None
                tr.update(
                    sym=sym, date=d,
                    or_width=(day["or_h"] - day["or_l"]) / atr if atr else None,
                    gap=((day["o"] - prev_c) / prev_c) if prev_c else None,
                    spy_aligned=(spy_dir.get(d) == tr["dir"]) if d in spy_dir else None,
                    atr_pct=atr / day["o"] if day["o"] else None,
                )
                trades.append(tr)
            print(f"  {sym}: {len(trades)} cumulative", file=sys.stderr)

    trades.sort(key=lambda t: t["date"])
    mid = len(trades) // 2
    tr_in, tr_out = trades[:mid], trades[mid:]
    print("\n" + "=" * 80)
    print(f"{len(trades)} ORB trades. IN {tr_in[0]['date']}→{tr_in[-1]['date']}  "
          f"OUT {tr_out[0]['date']}→{tr_out[-1]['date']}\n")
    print(show("baseline, all trades", stats([t["R_net"] for t in trades])))
    print(show("  out-of-sample half", stats([t["R_net"] for t in tr_out])))

    # each filter: (name, key, list of candidate cut rules)
    FILTERS = [
        ("RelVol (paper's own)", "relvol",
         [(f">= {x}", (lambda v, x=x: v >= x)) for x in (1.0, 1.5, 2.0)] +
         [(f"<= {x}", (lambda v, x=x: v <= x)) for x in (0.8, 1.0)]),
        ("OR width / ATR", "or_width",
         [(f"<= {x}", (lambda v, x=x: v <= x)) for x in (0.15, 0.25, 0.40)] +
         [(f">= {x}", (lambda v, x=x: v >= x)) for x in (0.25, 0.40)]),
        ("overnight gap", "gap",
         [(f"|gap| >= {x:.3f}", (lambda v, x=x: abs(v) >= x)) for x in (0.005, 0.010)] +
         [(f"|gap| <= {x:.3f}", (lambda v, x=x: abs(v) <= x)) for x in (0.005, 0.010)]),
        ("aligned with SPY's OR", "spy_aligned",
         [("aligned", lambda v: v is True), ("opposed", lambda v: v is False)]),
        ("ATR as % of price", "atr_pct",
         [(f">= {x:.3f}", (lambda v, x=x: v >= x)) for x in (0.015, 0.025)] +
         [(f"<= {x:.3f}", (lambda v, x=x: v <= x)) for x in (0.015, 0.025)]),
    ]
    tried = sum(len(f[2]) for f in FILTERS)

    print(f"\nFITTING {tried} candidate cuts across {len(FILTERS)} filters "
          f"on the FIRST half only")
    print("then applying each filter's best cut, untouched, to the second half\n")
    print(f"  {'filter':30s} {'best cut (in-sample)':22s} {'IN meanR':>9s} {'OUT n':>6s} "
          f"{'OUT meanR':>10s} {'OUT t':>7s}")
    results = []
    for name, key, cuts in FILTERS:
        best, best_mean = None, None
        for lbl, fn in cuts:
            sub = [t["R_net"] for t in tr_in if t.get(key) is not None and fn(t[key])]
            s = stats(sub)
            if s and s["n"] >= 30 and (best_mean is None or s["mean"] > best_mean):
                best, best_mean = (lbl, fn), s["mean"]
        if not best:
            print(f"  {name:30s} (no cut kept >=30 trades)")
            continue
        lbl, fn = best
        out = stats([t["R_net"] for t in tr_out if t.get(key) is not None and fn(t[key])])
        results.append((name, lbl, out))
        if out:
            print(f"  {name:30s} {lbl:22s} {best_mean:>+9.3f} {out['n']:>6d} "
                  f"{out['mean']:>+10.3f} {out['t']:>+7.2f}")
        else:
            print(f"  {name:30s} {lbl:22s} {best_mean:>+9.3f}      — too few out-of-sample")

    print(f"\nMULTIPLE COMPARISONS: {tried} cuts tried.")
    print(f"  raw 5% critical t ≈ 1.96")
    print(f"  Bonferroni-adjusted (alpha/{tried}) ≈ "
          f"{abs(st.NormalDist().inv_cdf(0.025 / tried)):.2f}")
    wins = [r for r in results if r[2] and r[2]["t"] > 1.96]
    strong = [r for r in results if r[2] and r[2]["t"] > abs(st.NormalDist().inv_cdf(0.025 / tried))]
    print(f"  filters surviving raw t>1.96 out-of-sample : {len(wins)}/{len(results)}")
    print(f"  filters surviving the adjusted threshold   : {len(strong)}/{len(results)}")
    print("\n  Expected false positives at raw 1.96 with this many cuts: "
          f"{tried * 0.05:.1f}. Read the raw column with that in mind.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
