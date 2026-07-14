"""Is the perp's "gap" the stock's gap? And does the fade work on the real stock?

The perp gap-fade came out at -262bps/trade (t=-3.21) where the stock backtest that
motivated it reported +73.9bps (t=+2.47). A sign flip that violent is either a
measurement artifact or a population difference, and the two demand opposite
responses. This separates them with the only evidence that can:

  1. GAP FIDELITY — for every perp gap event, read the SAME day's gap off the real
     stock (Alpaca SIP: official open vs prior official close). If the perp's gap
     and the stock's gap disagree, the port never measured the strategy.
  2. THE FADE ON THE STOCK — run the identical rule (short the open, cover 15:55)
     on the real stock's bars for those same events. If the stock fades and the perp
     does not, the instrument is guilty. If the stock ALSO continues, the +73.9bps
     never lived in this universe and the population is the difference.

Nothing here is tuned; both worlds get the same events and the same exit.

    backend-core/.venv/bin/python research/gapfade_verify.py
"""

from __future__ import annotations

import json
import os
import statistics as st
import sys
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from mss_full_backtest import metrics  # noqa: E402
from orb_paper_bot import _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
DATA = "https://data.alpaca.markets"
TRADES = os.path.join(os.path.dirname(__file__), "data", "gapfade_trades.jsonl")
CACHE = os.path.join(os.path.dirname(__file__), "data", "gapfade_stock")
OPEN_T, CLOSE_T = dtime(9, 30), dtime(15, 55)


def stock_day(c: httpx.Client, sym: str, d: str) -> dict | None:
    """Official open / prior close / 15:55 price for one session, from SIP 1m bars."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym}_{d}.json")
    if os.path.exists(p):
        j = json.load(open(p))
        return j or None
    d0 = (datetime.fromisoformat(d) - timedelta(days=6)).date().isoformat()
    d1 = (datetime.fromisoformat(d) + timedelta(days=1)).date().isoformat()
    r = c.get(f"{DATA}/v2/stocks/bars", timeout=60, params={
        "symbols": sym, "timeframe": "1Min", "feed": "sip", "limit": 10_000,
        "start": f"{d0}T00:00:00Z", "end": f"{d1}T00:00:00Z"})
    if r.status_code != 200:
        return None
    bars = (r.json().get("bars") or {}).get(sym, [])
    by_day: dict = {}
    for b in bars:
        dt = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
        t = dt.time()
        if not (OPEN_T <= t < dtime(16, 0)):
            continue
        e = by_day.setdefault(dt.date(), {"open": None, "c1555": None, "last": None})
        if e["open"] is None:
            e["open"] = b["o"]
        if t == CLOSE_T:
            e["c1555"] = b["o"]
        e["last"] = b["c"]
    target = datetime.fromisoformat(d).date()
    prior = [k for k in sorted(by_day) if k < target]
    out = {}
    if target in by_day and prior and by_day[target]["open"] and by_day[target]["c1555"]:
        pc = by_day[prior[-1]]["last"]
        cur = by_day[target]
        out = {"open": cur["open"], "prev_close": pc, "exit": cur["c1555"],
               "gap": cur["open"] / pc - 1,
               "ret_short": -(cur["c1555"] - cur["open"]) / cur["open"]}
    json.dump(out, open(p, "w"))
    return out or None


def main() -> int:
    tr = [json.loads(l) for l in open(TRADES)]
    idio = [t for t in tr if t["dir"] == -1 and t.get("n_gappers", 99) <= 3]
    kid, ksec = _keys()
    c = httpx.Client(headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec})

    print("=" * 108)
    print("GAP FIDELITY + FADE — perp'te olculen gap gercek hissenin gap'i mi?")
    print("(ayni olaylar, ayni kural: acilista short, 15:55'te kapat)\n")
    print(f"{'tarih':11s} {'sembol':7s} | {'PERP gap':>9s} {'HISSE gap':>10s} {'fark':>7s} |"
          f" {'PERP short':>11s} {'HISSE short':>12s}")
    print("-" * 108)

    rows, perp_r, stock_r = [], [], []
    for t in sorted(idio, key=lambda x: x["date"]):
        us = t["sym"].replace("USDT", "")
        sd = stock_day(c, us, t["date"])
        if not sd:
            print(f"{t['date']:11s} {us:7s} | {100*t['gap']/100:+8.2f}% {'VERI YOK':>10s}")
            continue
        pg, sg = t["gap"], 100 * sd["gap"]
        pr, sr = 1e4 * t["ret"], 1e4 * sd["ret_short"]
        rows.append((t["date"], us, pg, sg, pr, sr))
        perp_r.append({"ret": t["ret"], "t_out": t["t_out"]})
        stock_r.append({"ret": sd["ret_short"], "t_out": t["t_out"]})
        print(f"{t['date']:11s} {us:7s} | {pg:+8.2f}% {sg:+9.2f}% {sg-pg:+6.2f}% |"
              f" {pr:+10.1f}bps {sr:+11.1f}bps")

    if not rows:
        print("\nkarsilastirilabilir olay yok")
        return 1

    gd = [abs(r[3] - r[2]) for r in rows]
    agree = sum(1 for r in rows if abs(r[3] - r[2]) < 1.0)     # 1 puan icinde
    still = sum(1 for r in rows if r[3] >= 5.0)                # hissede de >= +5% gap
    print("\n" + "=" * 108)
    print("1) GAP SADAKATI")
    print(f"   perp gap ile hisse gap farki: medyan {st.median(gd):.2f} puan, "
          f"ort {st.mean(gd):.2f}, max {max(gd):.2f}")
    print(f"   1 puan icinde ortusen: {agree}/{len(rows)}")
    print(f"   hissede de gercekten >= +5% gap olan: {still}/{len(rows)}"
          f"  <- perp'in gap dedigi seyin kaci gercek hisse gap'i")

    print("\n2) FADE, IKI DUNYADA (ayni olaylar, ayni kural)")
    pm, sm = metrics(perp_r, 0.0), metrics(stock_r, 0.0)
    for lbl, m in (("PERP  (short)", pm), ("HISSE (short)", sm)):
        if m:
            print(f"   {lbl:14s} n={m['n']:<3d} ort {m['mean_bps']:+9.1f}bps  PF {m['pf']:5.2f}"
                  f"  win {100*m['win']:3.0f}%  t={m['t']:+5.2f}")

    print("\n   KARAR:")
    if sm and sm["mean_bps"] > 0 and pm["mean_bps"] < 0:
        print("   Hissede fade CALISIYOR, perp'te calismiyor -> ENSTRUMAN sucu.")
    elif sm and sm["mean_bps"] < 0:
        print("   Hissede de fade ZARARLI -> enstruman masum; bu evrende gap'ler DEVAM ediyor,")
        print("   +73.9bps'lik edge bu populasyonda yok (orijinal: S&P100; burasi kripto-agirlikli).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
