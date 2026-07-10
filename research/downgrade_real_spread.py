"""H5 downgrade walk-forward, with the transaction cost MEASURED instead of assumed.

Two runs disagreed, and the disagreement reduces to one number:

    at 5bps round trip  : out-of-sample +5.28%, PF 1.18
    at 10bps round trip : out-of-sample -1.22%, PF 0.96

The gross out-of-sample edge is +11.78% over 130 trades = **+0.091% per trade**, i.e. nine
basis points. A signal that small is decided by the spread, not by the strategy. So stop
assuming the spread and read it off the tape.

Alpaca's free tier serves NBBO quotes (`/v2/stocks/quotes`). For each trade this fetches
the quote in force at the entry instant and at the exit instant, and charges the actual
half-spread on each leg — crossing the book to get in and out, which is what a signal
follower does.

Why per-trade and not an average: a downgrade prints into a widening book. The spread at
the moment we trade is exactly the spread that is worst for us, and it is not the day's
mean. Averaging hides that.

The trade is a SHORT (downgrade → sell). Costs charged:
  entry : sell at the BID  → pay half the spread
  exit  : buy at the ASK   → pay half the spread
  plus  : an explicit commission/fee argument (0 for Alpaca cash equities)

Borrow is NOT charged and is argued to be negligible here: S&P 100 megacaps borrow at
roughly 0.5%/yr, and a ≤60-minute hold is ~0.00006%. SSR (Rule 201) can restrict shorting
after a 10% decline and is not modelled — it would only bite on the largest winners.

    python research/downgrade_real_spread.py --days 730
"""

from __future__ import annotations

import argparse
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import (  # noqa: E402
    CLOSE, LATENCY_S, MAX_HOLD_MIN, OPEN, SLS, SP100, TPS,
    aware, bars_after, fetch_news, is_downgrade,
)
from stocks_feasibility import _get, _headers, _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
QUOTES = "https://data.alpaca.markets/v2/stocks/quotes"


def half_spread(client, symbol: str, t: datetime) -> float | None:
    """Fractional half-spread from the NBBO in force at `t` (first quote at/after)."""
    r = _get(client, QUOTES, {"symbols": symbol, "feed": "sip", "limit": 1,
                              "start": t.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                              "end": (t + timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")})
    if r is None or r.status_code != 200:
        return None
    qs = r.json().get("quotes", {}).get(symbol) or []
    if not qs:
        return None
    bid, ask = qs[0]["bp"], qs[0]["ap"]
    if bid <= 0 or ask <= bid:
        return None
    mid = (ask + bid) / 2
    return (ask - bid) / 2 / mid


def simulate(bars, entry, tp, sl):
    """SHORT, gross of costs. Exits evaluated from the bar AFTER entry."""
    for b in bars:
        fav = (entry - b["l"]) / entry
        adv = (b["h"] - entry) / entry
        if adv >= sl:
            return -sl, "sl", b
        if fav >= tp:
            return tp, "tp", b
    return (entry - bars[-1]["c"]) / entry, "time", bars[-1]


def stats(nets):
    n = len(nets)
    if n == 0:
        return {"n": 0, "net": 0.0, "win": 0.0, "pf": None}
    w = [x for x in nets if x > 0]
    gl = -sum(x for x in nets if x < 0)
    return {"n": n, "net": sum(nets), "win": len(w) / n, "pf": (sum(w) / gl) if gl > 0 else None}


def fmt(s):
    if s["n"] == 0:
        return "n=0"
    pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
    return f"n={s['n']:<3d} net {100*s['net']:+7.2f}%  win {100*s['win']:3.0f}%  PF {pf}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=730)
    ap.add_argument("--commission-bps", type=float, default=0.0, help="0 for Alpaca cash")
    a = ap.parse_args()
    comm = a.commission_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=a.days)

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        news = fetch_news(c, SP100, start, end)
        events: dict[tuple[str, str], dict] = {}
        for n in news:
            if not is_downgrade(n["headline"]):
                continue
            t = aware(n["created_at"])
            et = t.astimezone(ET)
            if not (OPEN <= et.time() <= time(15, 0)) or et.weekday() >= 5:
                continue
            for sym in n.get("symbols", []):
                if sym not in SP100:
                    continue
                k = (sym, et.date().isoformat())
                if k not in events or t < events[k]["t"]:
                    events[k] = {"t": t, "sym": sym}
        evs = sorted(events.values(), key=lambda e: e["t"])
        print(f"{len(evs)} deduped intraday downgrade events\n")

        trades = []
        for i, e in enumerate(evs, 1):
            t_entry = e["t"] + timedelta(seconds=LATENCY_S)
            bs = bars_after(c, e["sym"], t_entry, MAX_HOLD_MIN)
            bs = [b for b in bs if aware(b["t"]) >= t_entry
                  and aware(b["t"]).astimezone(ET).time() <= CLOSE]
            if len(bs) < 3 or bs[0]["o"] <= 0:
                continue
            hs_in = half_spread(c, e["sym"], t_entry)
            if hs_in is None:
                continue
            trades.append({"t": e["t"], "sym": e["sym"], "entry": bs[0]["o"],
                           "bars": bs[1:], "hs_in": hs_in})
            if i % 25 == 0:
                print(f"  … {i}/{len(evs)} priced+quoted", file=sys.stderr)

        print(f"{len(trades)} trades with a real NBBO at entry\n")
        if len(trades) < 30:
            print("too few")
            return 1

        hs = [t["hs_in"] for t in trades]
        print("MEASURED HALF-SPREAD AT THE ENTRY INSTANT (not assumed)")
        print(f"  mean {1e4*st.mean(hs):.2f}bps   median {1e4*st.median(hs):.2f}bps   "
              f"p90 {1e4*sorted(hs)[int(.9*len(hs))]:.2f}bps   max {1e4*max(hs):.2f}bps")
        print(f"  implied round trip (both legs): mean {2e4*st.mean(hs):.2f}bps\n")

        # exit-instant spread, on the fitted cell only (one quote fetch per trade)
        mid = len(trades) // 2
        tr_in, tr_out = trades[:mid], trades[mid:]

        def grid(tset, cost_of):
            out = {}
            for tp in TPS:
                for sl in SLS:
                    nets = []
                    for t in tset:
                        r, _tag, _b = simulate(t["bars"], t["entry"], tp, sl)
                        nets.append(r - cost_of(t))
                    out[(tp, sl)] = stats(nets)
            return out

        def real_cost(t):
            return 2 * t["hs_in"] + comm      # assume exit spread ≈ entry spread

        g_in = grid(tr_in, real_cost)
        (tp, sl), s_in = max(g_in.items(), key=lambda kv: kv[1]["net"])
        print(f"IN-SAMPLE  {tr_in[0]['t']:%Y-%m-%d} → {tr_in[-1]['t']:%Y-%m-%d}")
        print(f"OUT-SAMPLE {tr_out[0]['t']:%Y-%m-%d} → {tr_out[-1]['t']:%Y-%m-%d}\n")
        print(f"fitted on the first half → TP {100*tp:.1f}% / SL {100*sl:.1f}%")
        print(f"  in-sample     : {fmt(s_in)}")

        # exit-instant quotes for the fitted cell
        nets_out, gross_out, costs = [], [], []
        for t in tr_out:
            r, _tag, bexit = simulate(t["bars"], t["entry"], tp, sl)
            hs_out = half_spread(c, t["sym"], aware(bexit["t"]) + timedelta(seconds=30))
            hs_out = hs_out if hs_out is not None else t["hs_in"]
            cost = t["hs_in"] + hs_out + comm
            costs.append(cost)
            gross_out.append(r)
            nets_out.append(r - cost)

        s_out = stats(nets_out)
        print(f"  OUT-OF-SAMPLE : {fmt(s_out)}   <-- real measured spread, both legs")
        print(f"    gross {100*sum(gross_out):+.2f}%  minus real cost {100*sum(costs):.2f}% "
              f"(mean {1e4*st.mean(costs):.2f}bps/trade)\n")

        g_out = grid(tr_out, real_cost)
        pos = sum(1 for s in g_out.values() if s["net"] > 0)
        print(f"SECOND-HALF GRID at measured cost — {pos}/{len(g_out)} cells positive")
        print("        " + "  ".join(f"SL {100*x:g}%".rjust(15) for x in SLS))
        for tp_ in TPS:
            cells = []
            for sl_ in SLS:
                s = g_out[(tp_, sl_)]
                pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
                cells.append(f"{100*s['net']:+7.2f}% ({pf})".rjust(15))
            print(f"  TP {100*tp_:>4.1f}% " + "  ".join(cells))

        print("\nWHAT THE COST ACTUALLY IS, vs what the two runs assumed")
        for label, bps in (("other agent", 5.0), ("my first run", 10.0)):
            s = stats([g - bps / 1e4 for g in gross_out])
            print(f"  assumed {bps:>4.1f}bps ({label:12s}): {fmt(s)}")
        s = stats(nets_out)
        print(f"  MEASURED {1e4*st.mean(costs):>4.1f}bps (per-trade)    : {fmt(s)}")

        per = defaultdict(float)
        for t, nv in zip(tr_out, nets_out):
            per[t["sym"]] += nv
        npos = sum(1 for v in per.values() if v > 0)
        print(f"\nper symbol out-of-sample: {npos}/{len(per)} names net-positive")
    print("\n(SHORT. Commission {:.0f}bps. Borrow ~0.5%/yr on megacaps => ~0.00006% for a 60m "
          "hold, not charged. SSR not modelled.)".format(a.commission_bps))
    return 0


if __name__ == "__main__":
    sys.exit(main())
