"""Independent replication of Zarattini, Barbon & Aziz (2024), 5-minute ORB.

  "A Profitable Day Trading Strategy For The U.S. Equity Market"
  Swiss Finance Institute Research Paper No. 24-98, SSRN 4729284

Rules taken verbatim from the paper (§Strategy Definition), not from my prior of what
"opening range breakout" means. My first attempt at ORB got three of them wrong, so they
are spelled out here:

  1. Opening range = the first 5-minute candle (09:30-09:35 ET).
  2. DIRECTION IS FIXED BY THAT CANDLE.  Bullish OR candle (close > open) -> long only.
     Bearish -> short only. "We would not go for a long position even if the price broke
     above the 5-minute opening range candlestick."  My version took whichever side broke
     first, which is a different (and much noisier) strategy.
  3. Entry = a stop order at the OR high (long) / OR low (short), any time after 09:35.
  4. Stop loss = 10% of the 14-day ATR, from the entry price.  R := that distance.
  5. Exit = end of day, or the stop.  There is NO profit target.
  6. Filters ("Stocks in Play"): price > $5, 14-day avg volume > 1,000,000 shares,
     14-day ATR > $0.50, then rank by Relative Volume and take the top names.
       RelVol(t,j) = OR-volume(t,j) / mean(OR-volume(t-1..t-14, j))
  7. Costs: $0.0035/share commission (IBKR Pro Tiered).  Position sized so that a stop
     costs 1% of the capital allocated to that position; max 4x leverage.

The paper reports an annualised alpha of 33% on QQQ and 1,484% cumulative on TQQQ over
2016-2023.  Those are extraordinary claims from authors with a commercial interest (Aziz
founded a day-trading education business), so this replicates the mechanics and reports
what our own data says.

Deviations, stated rather than buried:
  - Universe is the S&P 100, not ~7,000 US equities. Alpaca's free tier makes a 7,000-name
    scan impractical, and a declared blue-chip list cannot be accused of survivorship
    selection. It is also, per the paper's own Figure 4, the LESS favourable universe:
    their edge concentrates in high-relative-volume small caps.
  - Period is the last 2 years, not 2016-2023, because that is the free SIP history.
  - P&L is reported per-trade in R and in percent, not as a levered portfolio equity
    curve. Leverage multiplies both sides and cannot create an edge.

Reported the way the rest of this repo reports: per-symbol, walk-forward, with a t-stat
against the correct critical value, and the trade-level concentration.

    python research/orb_replication.py --days 730
"""

from __future__ import annotations

import argparse
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100, aware  # noqa: E402
from intraday_momentum import fetch_bars  # noqa: E402
from stocks_feasibility import _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
OPEN, OR_END, CLOSE = time(9, 30), time(9, 35), time(16, 0)

ATR_DAYS = 14
STOP_ATR_FRAC = 0.10          # paper: stop = 10% of the 14-day ATR
COMMISSION_PER_SHARE = 0.0035
MIN_PRICE = 5.0
MIN_AVG_VOL = 1_000_000
MIN_ATR = 0.50
TOP_RELVOL = 20               # paper trades the highest-ranked names


def sessions(bars):
    days = defaultdict(list)
    for b in bars:
        t = aware(b["t"]).astimezone(ET)
        if t.weekday() >= 5 or not (OPEN <= t.time() <= CLOSE):
            continue
        b["et"] = t
        days[t.date()].append(b)
    return {d: sorted(v, key=lambda x: x["et"]) for d, v in days.items() if len(v) > 300}


def daily_stats(days):
    """Per day: OHLC, volume, OR candle, OR volume. Then ATR(14) and avg volume(14)."""
    out = {}
    for d, bars in days.items():
        orb = [b for b in bars if b["et"].time() < OR_END]
        if not orb:
            continue
        out[d] = {
            "o": bars[0]["o"], "h": max(b["h"] for b in bars),
            "l": min(b["l"] for b in bars), "c": bars[-1]["c"],
            "v": sum(b.get("v", 0) for b in bars),
            "or_o": orb[0]["o"], "or_c": orb[-1]["c"],
            "or_h": max(b["h"] for b in orb), "or_l": min(b["l"] for b in orb),
            "or_v": sum(b.get("v", 0) for b in orb),
            "bars": bars,
        }
    ds = sorted(out)
    for i, d in enumerate(ds):
        if i < ATR_DAYS:
            continue
        prev = [out[ds[j]] for j in range(i - ATR_DAYS, i)]
        trs = []
        for j in range(1, len(prev)):
            a, b = prev[j - 1], prev[j]
            trs.append(max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])))
        out[d]["atr"] = st.mean(trs) if trs else None
        out[d]["avg_vol"] = st.mean([p["v"] for p in prev])
        orv = [p["or_v"] for p in prev if p["or_v"] > 0]
        out[d]["relvol"] = (out[d]["or_v"] / st.mean(orv)) if orv else None
    return out


def simulate(day) -> dict | None:
    """The paper's rule. Returns a trade dict or None (no setup / no trigger)."""
    atr = day.get("atr")
    if not atr or atr < MIN_ATR or day["o"] < MIN_PRICE:
        return None
    if day.get("avg_vol", 0) < MIN_AVG_VOL:
        return None

    bullish = day["or_c"] > day["or_o"]
    bearish = day["or_c"] < day["or_o"]
    if not (bullish or bearish):
        return None                       # doji: the paper takes no side

    direction = 1 if bullish else -1
    level = day["or_h"] if bullish else day["or_l"]
    R = STOP_ATR_FRAC * atr               # the paper's unit of risk, in dollars
    if R <= 0:
        return None

    post = [b for b in day["bars"] if b["et"].time() >= OR_END]
    entry = None
    for i, b in enumerate(post):
        if (bullish and b["h"] >= level) or (bearish and b["l"] <= level):
            # Stop-checking starts on the NEXT bar. The breakout bar's low/high also
            # covers the seconds BEFORE the stop order filled; with a stop only 10% of
            # ATR wide, that pre-entry range would fire the stop on almost every trade.
            # (Same reverse-lookahead that bit strategy_exit.py and straddle_tick.py.)
            entry, rest = level, post[i + 1:]
            break
    if entry is None or not rest:
        return None                       # never broke its own range

    stop = entry - direction * R
    exit_px, tag = None, "eod"
    for b in rest:
        if (direction > 0 and b["l"] <= stop) or (direction < 0 and b["h"] >= stop):
            exit_px, tag = stop, "stop"
            break
    if exit_px is None:
        exit_px = rest[-1]["c"]

    # MFE/MAE in units of R, two versions, because they answer different questions.
    #   ridden      : entry -> actual exit. Its MAE is pinned at -1R by the stop itself,
    #                 so it says nothing about whether the stop was well placed.
    #   counterfactual: entry -> close, ignoring the stop. THIS is the one that shows
    #                 whether the stop killed trades that would have recovered, and how
    #                 far a take-profit could have reached.
    # Descriptive only. Picking TP/SL off these distributions is fitting to realised paths.
    def excursions(bars, honour_stop):
        mfe = mae = 0.0
        for bb in bars:
            hi, lo = (bb["h"], bb["l"]) if direction > 0 else (bb["l"], bb["h"])
            mfe = max(mfe, direction * (hi - entry) / R)
            adv = direction * (lo - entry) / R
            mae = min(mae, adv)
            if honour_stop and adv <= -1.0:
                break
        return mfe, mae

    mfe_s, mae_s = excursions(rest, True)
    mfe_n, mae_n = excursions(rest, False)

    gross = direction * (exit_px - entry)
    # Commission is per share, both legs. Sized so a stop costs 1% of allocated capital,
    # i.e. shares = 0.01 * capital / R -> commission per unit of R is 2*c/R (capital-free).
    comm_in_R = 2 * COMMISSION_PER_SHARE / R
    return {"R_gross": gross / R, "R_net": gross / R - comm_in_R, "tag": tag,
            "pct": direction * (exit_px - entry) / entry, "relvol": day.get("relvol"),
            "dir": direction, "entry": entry, "R_dollars": R,
            "mfe": mfe_s, "mae": mae_s,
            "mfe_nostop": mfe_n, "mae_nostop": mae_n}


def agg(rs):
    n = len(rs)
    if n == 0:
        return {"n": 0}
    w = [x for x in rs if x > 0]
    gl = -sum(x for x in rs if x < 0)
    sd = st.stdev(rs) if n > 1 else 0.0
    return {"n": n, "sum": sum(rs), "mean": st.mean(rs), "win": len(w) / n,
            "pf": (sum(w) / gl) if gl > 0 else float("inf"), "sd": sd,
            "t": (st.mean(rs) / (sd / math.sqrt(n))) if sd else 0.0}


def crit_t(df):
    tbl = {5: 2.57, 10: 2.23, 20: 2.09, 30: 2.04, 60: 2.00, 120: 1.98}
    for k in sorted(tbl):
        if df <= k:
            return tbl[k]
    return 1.96


def line(lbl, s):
    if not s or s["n"] == 0:
        return f"  {lbl:24s} n=0"
    pf = "inf" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
    return (f"  {lbl:24s} n={s['n']:<4d} totR {s['sum']:+7.1f}  meanR {s['mean']:+.3f}  "
            f"win {100*s['win']:3.0f}%  PF {pf:>5s}  t={s['t']:+.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--symbols", type=int, default=40)
    a = ap.parse_args()

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)
    universe = SP100[: a.symbols]

    # gather every candidate trade, keyed by date so Relative Volume can rank within a day
    by_day: dict[datetime, list[dict]] = defaultdict(list)
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        for sym in universe:
            try:
                bars = fetch_bars(c, sym, start, end)
            except Exception as exc:
                print(f"{sym}: {exc}", file=sys.stderr)
                continue
            ds = daily_stats(sessions(bars))
            hits = 0
            for d, day in ds.items():
                tr = simulate(day)
                if tr:
                    tr["sym"], tr["date"] = sym, d
                    by_day[d].append(tr)
                    hits += 1
            print(f"  {sym}: {len(ds)} sessions, {hits} trades", file=sys.stderr)

    # "Stocks in Play": within each day, keep the highest Relative Volume names
    trades = []
    for d, cands in by_day.items():
        ranked = sorted([t for t in cands if t["relvol"]], key=lambda t: -t["relvol"])
        trades.extend(ranked[:TOP_RELVOL])
    trades.sort(key=lambda t: t["date"])
    if len(trades) < 40:
        print(f"only {len(trades)} trades; too few")
        return 1

    print("\n" + "=" * 78)
    print(f"Zarattini/Barbon/Aziz 5-minute ORB — {len(universe)} names, "
          f"{trades[0]['date']} → {trades[-1]['date']}")
    print(f"stop = {100*STOP_ATR_FRAC:.0f}% of ATR(14) = 1R;  exit at EoD or stop;  "
          f"${COMMISSION_PER_SHARE}/share both legs\n")

    net = [t["R_net"] for t in trades]
    print(line("ALL TRADES (in R)", agg(net)))
    print(line("  gross of commission", agg([t["R_gross"] for t in trades])))
    s = agg(net)
    cv = crit_t(s["n"] - 1)
    print(f"\n  t={s['t']:+.2f} vs critical {cv:.2f} → "
          f"{'SIGNIFICANT' if abs(s['t']) > cv else 'NOT distinguishable from zero'}")

    print("\nWALK-FORWARD (chronological halves; nothing is fitted, so both are honest)")
    mid = len(trades) // 2
    print(line("first half", agg([t["R_net"] for t in trades[:mid]])))
    print(line("second half", agg([t["R_net"] for t in trades[mid:]])))

    print("\nBY DIRECTION (the paper's key claim is the OR candle picks the side)")
    for d, lbl in ((1, "long (bullish OR)"), (-1, "short (bearish OR)")):
        print(line(lbl, agg([t["R_net"] for t in trades if t["dir"] == d])))

    print("\nBY EXIT")
    for tag in ("stop", "eod"):
        sub = [t["R_net"] for t in trades if t["tag"] == tag]
        print(line(tag, agg(sub)))

    print("\nBY RELATIVE VOLUME QUARTILE (paper: PnL rises with RelVol — its central claim)")
    ok = sorted([t for t in trades if t["relvol"]], key=lambda t: t["relvol"])
    q = max(len(ok) // 4, 1)
    for i, lbl in enumerate(["lowest 25%", "25-50%", "50-75%", "highest 25%"]):
        part = ok[i * q:(i + 1) * q] if i < 3 else ok[3 * q:]
        if not part:
            continue
        med = st.median([t["relvol"] for t in part])
        print(f"  {lbl:14s} " + line("", agg([t["R_net"] for t in part]))[26:]
              + f"   medRelVol {med:.2f}")

    print("\nCONCENTRATION")
    srt = sorted(net, reverse=True)
    tot = sum(net)
    for k in (1, 5, 10):
        share = sum(srt[:k])
        print(f"  best {k:>2d} trade(s): {share:+.1f}R = {100*share/tot:.0f}% of the total"
              if tot else "")
    per = defaultdict(float)
    for t in trades:
        per[t["sym"]] += t["R_net"]
    npos = sum(1 for v in per.values() if v > 0)
    print(f"  {npos}/{len(per)} symbols net-positive; median symbol "
          f"{st.median(list(per.values())):+.2f}R")

    print("\n(1R = 10% of ATR(14). A trade that runs to the close in a trend can be many R;")
    print(" the paper's headline returns come from leverage applied to this R stream.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
