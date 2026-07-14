"""Can the S&P 100 gap fade actually be traded on Binance? The faithful test.

Two mistakes in the first intersection run, both mine, both fixed here:

  1. WRONG FILTER. gapfade_binance counted the day's gappers over BINANCE's 117
     names. The rule counts them over the S&P 100. A day that is idiosyncratic in
     one roster is crowded in the other, so that run was not the strategy. Here the
     EVENT LIST comes from the S&P 100 exactly as the rule specifies (stock daily
     bars, gap >= +5%, <= 3 gappers in the S&P 100 that day) — and only then do we
     ask which of those events Binance can price.

  2. WRONG LIQUIDITY BAR. I excluded every perp under $5M/day. The position is
     $5,000. A $500k/day book absorbs that at 1% of its volume; the binding
     constraint is the SPREAD, not the volume. So no volume filter — instead the
     spread is ESTIMATED per symbol from the data (median 1-bar high/low range in
     the quiet overnight hours is an upper bound on the round-trip spread) and
     charged on top of the taker fee. A name whose spread eats the edge disqualifies
     itself with a number instead of an arbitrary threshold.

Output per event: is it listed on Binance, is there perp data that day, what the
trade made on the PERP vs on the STOCK, and what the estimated spread costs.

    backend-core/.venv/bin/python research/gapfade_tradable.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100  # noqa: E402
from gapfade_binance import CACHE as G5M, GAP_IDIO_MAX, GAP_MIN, session_marks  # noqa: E402
from gapfade_sp100 import BIN_END, BIN_START, FULL_END, FULL_START, clustered_t, daily, event_prices  # noqa: E402
from mss_full_backtest import metrics  # noqa: E402
from orb_binance import FEE_RT  # noqa: E402
from orb_paper_bot import _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
FAPI = "https://fapi.binance.com"


def spread_bps(bars: list[list]) -> float:
    """Upper bound on the round-trip spread: median 5m high/low range during the
    quiet hours (02:00-06:00 ET), when almost nothing but the spread moves price."""
    rng = []
    for b in bars:
        dt = datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(ET)
        if 2 <= dt.hour < 6 and b[1] > 0:
            rng.append(1e4 * (b[2] - b[3]) / b[1])
    return st.median(rng) if len(rng) > 50 else float("nan")


def main() -> int:
    kid, ksec = _keys()
    ac = httpx.Client(headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec},
                      timeout=90)
    bc = httpx.Client(timeout=30)

    # --- Binance: which S&P100 names are listed, and their perp bars/spread ---
    info = bc.get(FAPI + "/fapi/v1/exchangeInfo").json()
    tick = {t["symbol"]: float(t["quoteVolume"])
            for t in bc.get(FAPI + "/fapi/v1/ticker/24hr").json()}
    listed = {}
    for s in info["symbols"]:
        base = s["symbol"].replace("USDT", "")
        if (s.get("underlyingType") == "EQUITY" and s["status"] == "TRADING"
                and base in set(SP100)):
            p = os.path.join(G5M, f"{s['symbol']}.json")
            if os.path.exists(p):
                bars = json.load(open(p))
                listed[base] = {"sym": s["symbol"], "marks": session_marks(bars),
                                "vol": tick.get(s["symbol"], 0),
                                "spread": spread_bps(bars),
                                "onboard": datetime.fromtimestamp(
                                    s.get("onboardDate", 0) / 1000, timezone.utc).date()}

    print("=" * 100)
    print("GAP FADE — S&P100 KURALI, BINANCE'TE ISLEM: hangi olaylar gercekten alinabilirdi?")
    print(f"\nS&P100'den Binance'te listeli: {len(listed)} sembol")
    print(f"{'sembol':8s} {'listing':12s} {'24s hacim($)':>14s} {'spread(bps)':>12s}")
    for base, v in sorted(listed.items(), key=lambda x: -x[1]["vol"]):
        sp = f"{v['spread']:.1f}" if not math.isnan(v["spread"]) else "?"
        print(f"{base:8s} {str(v['onboard']):12s} {v['vol']:14,.0f} {sp:>12s}")

    # --- events: the S&P100 rule, exactly ---
    dd = daily(ac, SP100, FULL_START, FULL_END)
    gaps: dict = defaultdict(list)
    for sym, rows in dd.items():
        for i in range(1, len(rows)):
            d, o, _ = rows[i]
            pc = rows[i - 1][2]
            if not (BIN_START <= d <= BIN_END) or not pc:
                continue
            if o / pc - 1 >= GAP_MIN:
                gaps[d].append((sym, o / pc - 1))

    events = []
    for d in sorted(gaps):
        if len(gaps[d]) > GAP_IDIO_MAX:
            continue
        for sym, g in gaps[d]:
            events.append({"date": d, "sym": sym, "gap": 100 * g, "n": len(gaps[d])})

    print(f"\nS&P100 kuralinin urettigi olay (ayni pencere): {len(events)}")
    print(f"{'tarih':11s} {'sembol':7s} {'gap':>7s} | {'Binance?':>9s} | "
          f"{'HISSE short':>12s} {'PERP short':>11s} {'PERP net':>10s}")
    print("-" * 100)

    stock_tr, perp_tr = [], []
    n_listed = n_data = 0
    for e in events:
        sp = event_prices(ac, e["sym"], e["date"])
        if not sp:
            continue
        srow = {**e, "ret": sp["ret_short"], "t_out": e["date"]}
        stock_tr.append(srow)

        L = listed.get(e["sym"])
        tag, pr, pn = "yok", None, None
        if L:
            n_listed += 1
            m = L["marks"].get(datetime.fromisoformat(e["date"]).date())
            if m:
                n_data += 1
                t_in, entry = m["open"]
                t_out, px = m["exit"]
                ret = -(px - entry) / entry
                sprd = 0.0 if math.isnan(L["spread"]) else L["spread"] / 1e4
                pr = ret
                pn = ret - FEE_RT - sprd
                perp_tr.append({**e, "ret": ret, "ret_net": pn, "t_out": e["date"],
                                "spread_bps": L["spread"]})
                tag = "VAR"
            else:
                tag = "veri yok"
        print(f"{e['date']:11s} {e['sym']:7s} {e['gap']:+6.2f}% | {tag:>9s} | "
              f"{1e4*sp['ret_short']:+11.1f}bps "
              f"{(f'{1e4*pr:+10.1f}bps' if pr is not None else '          —')} "
              f"{(f'{1e4*pn:+9.1f}bps' if pn is not None else '         —')}")

    def rep(lbl, tr, key="ret"):
        if len(tr) < 2:
            print(f"\n{lbl}: n={len(tr)} — yetersiz")
            return
        s = [{**t, "ret": t[key]} for t in tr]
        for t in s:
            t["t_out"] = int(datetime.fromisoformat(t["date"]).timestamp() * 1000)
        m = metrics(s, 0.0)
        ct, nd = clustered_t([{**t, "ret": t[key]} for t in tr])
        print(f"\n{lbl}")
        print(f"  n={m['n']:<3d} ort {m['mean_bps']:+7.1f}bps  PF {m['pf']:5.2f}"
              f"  win {100*m['win']:3.0f}%  maxDD {m['mdd_pp']:5.1f}pp"
              f"  |  t havuz {m['t']:+.2f}  t GUN-KUMELENMIS {ct:+.2f} ({nd} gun)")

    print("\n" + "=" * 100)
    print(f"olaylarin {n_listed}/{len(events)}'i Binance'te listeli isimlerde, "
          f"{n_data}'inde o gun perp verisi VAR (listing tarihinden sonra)")
    rep("TUM OLAYLAR — gercek hisse (brut)", stock_tr)
    rep("BINANCE'TE ALINABILEN OLAYLAR — hisse (brut)",
        [t for t in stock_tr if any(p["date"] == t["date"] and p["sym"] == t["sym"]
                                    for p in perp_tr)])
    rep("BINANCE'TE ALINABILEN OLAYLAR — perp (brut)", perp_tr)
    rep("BINANCE'TE ALINABILEN OLAYLAR — perp (net: 10bps fee + spread)",
        perp_tr, key="ret_net")
    if perp_tr:
        sp_med = st.median([t["spread_bps"] for t in perp_tr
                            if not math.isnan(t["spread_bps"])] or [float("nan")])
        print(f"\n  medyan tahmini spread: {sp_med:.1f}bps  (fee 10bps ustune)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
