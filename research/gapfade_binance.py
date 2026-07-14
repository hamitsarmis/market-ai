"""Idiosyncratic gap-up fade on Binance tokenized equity perps.

THE SETUP. The ORB is dead in both worlds (gross t=+0.5 on the perp AND on the
underlying stock — research/orb_binance.py, research/orb_perp_vs_stock.py). But
that same comparison proved something valuable: the perps TRACK. On shared days
the perp and the stock take the same direction 93-100% of the time and their gross
returns agree within ~0.6bps. So a stock strategy with a real edge can be run on
the perp, with free real-time data and no broker.

The ORB bot carried a second strategy whose edge is an order of magnitude bigger:

  GAP FADE (orb_paper_bot.py, backtested 2y on the S&P100):
    a stock opens >= +5% above its prior close, and AT MOST 3 names in the whole
    universe gap that day (so it is a stock-specific story, not a market event)
    -> SHORT at the open, cover at 15:55. No stop, no target.
    Reported: +73.9bps/trade gross, t=+2.47, walk-forward strengthening,
    42/62 symbols positive. Below the Bonferroni bar for the cells tried, which is
    exactly why it was put on a forward test rather than declared true.

A 10bps round-trip kills a 2bps ORB edge. Next to a 74bps edge it is noise. That
asymmetry is the whole reason this is worth measuring on the perps.

PORT. The gap is the same quantity in both worlds: the perp trades overnight, so by
09:30 ET it has already priced the stock's gap. gap = (09:30 ET open) / (prior
session's last pre-16:00 close) - 1, read off the perp itself.

  - 5m bars suffice: the strategy has NO intrabar stop, so nothing is decided
    inside a bar. Entry = the 09:30 bar's open, exit = the 15:55 bar's open.
  - the gapper COUNT is taken over ALL 117 equity perps, not just the liquid ones.
    Counting only the tradable subset would let a market-wide event slip through
    the idiosyncrasy filter, which is the filter's entire job.
  - only names above LIQ_MIN are actually traded; the rest exist to be counted.
  - costs: 10bps taker RT + real funding history. Slippage not modeled — a 5%
    gapper's open is a violent tape, so the net numbers here are OPTIMISTIC.

Cells (pre-registered): the registered strategy (gap-up short, idio<=3), plus two
controls that cost nothing and can only embarrass it — the NON-idio days (gap-up on
a day with >3 gappers: should be weaker if the filter means anything) and the
mirror (gap-down long). The mirror is exploratory and labeled as such.

    backend-core/.venv/bin/python research/gapfade_binance.py
"""

from __future__ import annotations

import json
import os
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from mss_full_backtest import metrics, sharpe_annual  # noqa: E402
from orb_binance import ETFS, FEE_RT, LIQ_MIN, fetch_funding, get  # noqa: E402

ET = ZoneInfo("America/New_York")
FAPI = "https://fapi.binance.com"
CACHE = os.path.join(os.path.dirname(__file__), "data", "gapfade_5m")
OUT = os.path.join(os.path.dirname(__file__), "data", "gapfade_trades.jsonl")

GAP_MIN = 0.05                 # +5% open vs prior close   (orb_paper_bot.GAP_MIN)
GAP_IDIO_MAX = 3               # more simultaneous gappers = market event, stand aside
OPEN_T, CLOSE_T = dtime(9, 30), dtime(15, 55)
SESS_END = dtime(16, 0)


def fetch_5m(c: httpx.Client, sym: str, start: int) -> list[list]:
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym}.json")
    out = json.load(open(p)) if os.path.exists(p) else []
    s = out.pop()[0] if out else start
    while s < time.time() * 1000:
        k, t_req = get(c, "/fapi/v1/klines", symbol=sym, interval="5m",
                       startTime=s, limit=1500)
        if not isinstance(k, list) or not k:
            break
        for b in k:
            if b[0] + 300_000 > t_req:
                continue
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]),
                            float(b[4]), float(b[7])])
        s = k[-1][0] + 300_000
        time.sleep(0.2)
    tmp = p + ".tmp"
    json.dump(out, open(tmp, "w"))
    os.replace(tmp, p)
    return out


def session_marks(bars: list[list]) -> dict:
    """{date: {"open": (ms, px), "close1555": (ms, px), "prev_close": px}} in ET."""
    day: dict = defaultdict(lambda: {"open": None, "c1555": None, "last": None})
    for b in bars:
        dt = datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(ET)
        if dt.weekday() >= 5:
            continue
        d, t = dt.date(), dt.time()
        if t == OPEN_T:
            day[d]["open"] = (b[0], b[1])            # the 09:30 bar's OPEN
        if t == CLOSE_T:
            day[d]["c1555"] = (b[0], b[1])           # exit fills at its open
        if OPEN_T <= t < SESS_END:
            day[d]["last"] = b[4]                    # session close (pre-16:00)
    out = {}
    days = sorted(day)
    for i, d in enumerate(days):
        if i == 0:
            continue
        prev = day[days[i - 1]]["last"]
        cur = day[d]
        if prev and cur["open"] and cur["c1555"]:
            out[d] = {"open": cur["open"], "exit": cur["c1555"], "prev_close": prev,
                      "gap": cur["open"][1] / prev - 1}
    return out


def main() -> int:
    c = httpx.Client()
    info = c.get(FAPI + "/fapi/v1/exchangeInfo", timeout=30).json()
    tick = {t["symbol"]: float(t["quoteVolume"])
            for t in c.get(FAPI + "/fapi/v1/ticker/24hr", timeout=30).json()}
    eq = [s for s in info["symbols"]
          if s.get("underlyingType") == "EQUITY" and s["status"] == "TRADING"]
    print(f"evren: {len(eq)} tokenize hisse perp (gapper sayimi TUMU uzerinden)")
    liquid = {s["symbol"] for s in eq if tick.get(s["symbol"], 0) >= LIQ_MIN}
    stocks = {s for s in liquid if s.replace("USDT", "") not in ETFS}
    print(f"islem edilebilir (>= ${LIQ_MIN:,}/gun, ETF haric): {len(stocks)} sembol\n")

    marks, funds = {}, {}
    for s in eq:
        sym = s["symbol"]
        bars = fetch_5m(c, sym, s.get("onboardDate", 0))
        if len(bars) < 500:
            continue
        marks[sym] = session_marks(bars)
        if sym in stocks:
            funds[sym] = sorted(fetch_funding(c, sym, s.get("onboardDate", 0)))
        print(f"  {sym}: {len(bars):,} bar, {len(marks[sym])} seans", file=sys.stderr, flush=True)

    # gap-up sayimi: TUM evren uzerinden, gun bazinda
    up_by_day: dict = defaultdict(list)
    dn_by_day: dict = defaultdict(list)
    for sym, m in marks.items():
        for d, v in m.items():
            if v["gap"] >= GAP_MIN:
                up_by_day[d].append(sym)
            if v["gap"] <= -GAP_MIN:
                dn_by_day[d].append(sym)

    def trade(sym, d, v, direction) -> dict:
        t_in, e = v["open"]
        t_out, px = v["exit"]
        ret = direction * (px - e) / e
        f = sum(r for ts, r in funds.get(sym, []) if t_in < ts <= t_out)
        return {"sym": sym, "date": str(d), "dir": direction, "gap": round(100 * v["gap"], 2),
                "entry": e, "exit": px, "t_in": t_in, "t_out": t_out,
                "ret": ret, "funding": -direction * f,
                "ret_net": ret - FEE_RT - direction * f}

    idio, crowd, mirror = [], [], []
    for d, syms in up_by_day.items():
        n = len(syms)
        for sym in syms:
            if sym not in stocks:
                continue
            t = trade(sym, d, marks[sym][d], -1)          # FADE the gap-up: short
            t["n_gappers"] = n
            (idio if n <= GAP_IDIO_MAX else crowd).append(t)
    for d, syms in dn_by_day.items():
        n = len(syms)
        if n > GAP_IDIO_MAX:
            continue
        for sym in syms:
            if sym not in stocks:
                continue
            t = trade(sym, d, marks[sym][d], 1)           # mirror: fade the gap-down (long)
            t["n_gappers"] = n
            mirror.append(t)

    for lst in (idio, crowd, mirror):
        lst.sort(key=lambda t: t["t_out"])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        for t in idio + crowd + mirror:
            f.write(json.dumps(t) + "\n")

    def show(lbl, tr):
        if len(tr) < 2:
            print(f"  {lbl:34s} n={len(tr)}  (yetersiz)")
            return
        g = metrics(tr, 0.0)
        n = metrics([{**t, "ret": t["ret_net"]} for t in tr], 0.0)
        sa, _ = sharpe_annual([{**t, "ret": t["ret_net"]} for t in tr], 0.0)
        fm = 1e4 * st.mean([t["funding"] for t in tr])
        print(f"  {lbl:34s} n={g['n']:<4d}")
        print(f"      brut  ort {g['mean_bps']:+8.1f}bps  PF {g['pf']:5.2f}  win {100*g['win']:3.0f}%"
              f"  t={g['t']:+5.2f}  maxDD {g['mdd_pp']:6.1f}pp")
        print(f"      net   ort {n['mean_bps']:+8.1f}bps  PF {n['pf']:5.2f}  win {100*n['win']:3.0f}%"
              f"  t={n['t']:+5.2f}  maxDD {n['mdd_pp']:6.1f}pp  Shp(ann) {sa or 0:+.2f}"
              f"  | funding {fm:+.1f}bps")

    print("=" * 104)
    print("IDIOSYNCRATIC GAP FADE — Binance tokenize hisse perp")
    print(f"kural: acilis >= +{100*GAP_MIN:.0f}% VE o gun <= {GAP_IDIO_MAX} gapper -> 09:30 ET short, 15:55 ET kapat")
    print(f"maliyet: {1e4*FEE_RT:.0f}bps taker RT + gercek funding | slipaj YOK (net'ler iyimser)\n")
    show("KAYITLI STRATEJI (idio gap-up short)", idio)
    print()
    show("kontrol: kalabalik gun (>3 gapper)", crowd)
    print()
    show("kesif: ayna (idio gap-down long)", mirror)

    if len(idio) >= 5:
        print("\nSEMBOL BAZINDA (kayitli strateji, net):")
        by = defaultdict(list)
        for t in idio:
            by[t["sym"]].append(t)
        rows = []
        for sym, g in by.items():
            m = metrics([{**t, "ret": t["ret_net"]} for t in g], 0.0)
            tot = 1e4 * sum(t["ret_net"] for t in g)
            rows.append((tot / len(g), sym, len(g), tot))
        for mb, sym, n, tot in sorted(rows, reverse=True):
            print(f"  {sym:12s} n={n:<3d} ort {mb:+8.1f}bps  tot {tot/100:+7.2f}%")
        pos = sum(1 for r in rows if r[0] > 0)
        print(f"\n  net-pozitif sembol: {pos}/{len(rows)}")
        print("\nTRADE LISTESI (kayitli strateji):")
        for t in idio:
            print(f"  {t['date']}  {t['sym']:12s} gap {t['gap']:+6.2f}%  gapper={t['n_gappers']}"
                  f"  brut {1e4*t['ret']:+8.1f}bps  net {1e4*t['ret_net']:+8.1f}bps")
    print(f"\ntrade dosyasi: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
