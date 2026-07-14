"""BOS Trend Continuation on the Nasdaq — the deep sample the perp cannot give.

Binance has no Nasdaq-100 index perp. The closest instrument is QQQUSDT, the
Nasdaq-100 ETF perp — but it listed on 2026-04-06, so it carries barely three
months. Three months of a strategy that trades a few times a week is not evidence;
the PAXG window study just showed that any short window produces whatever profit
factor you want (PF >= 20 in 4% of 17-day windows, max 69).

So the Nasdaq is measured twice:

  QQQUSDT (Binance perp, 24/7)  — what would actually be traded. Short.
  QQQ     (Alpaca SIP, the real ETF, regular hours, years of history) — the deep
          sample. This is also what TradingView would show on a QQQ chart, since a
          TV equity chart is regular-hours by default, so it is the faithful test of
          the claim as the user would see it.

The two differ in one honest way: the perp trades through the night, the ETF gaps
over it. The strategy is a continuous state machine, so the ETF version simply sees
those gaps as bars. That is exactly what a TradingView backtest on QQQ does, and it
is what the strategy would do on any equity chart.

Costs: gross, and net at the venue's own fee — 10bps taker round trip on the perp,
and ~2bps for the ETF (retail equity commission is zero at Alpaca; the spread on QQQ
is about a cent on a $600 name).

    backend-core/.venv/bin/python research/bos_nasdaq.py
"""

from __future__ import annotations

import json
import os
import statistics as st
import sys
import time
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from bos_continuation import FEE_RT, fetch, line, run, stats  # noqa: E402
from orb_paper_bot import _keys  # noqa: E402

DATA = "https://data.alpaca.markets"
CACHE = os.path.join(os.path.dirname(__file__), "data", "bos_5m")
ETF_FEE = 2e-4                      # ~2bps: commission 0, spread ~1 cent on ~$600


def fetch_alpaca_5m(sym: str, years: int = 4) -> list[list]:
    """5m SIP bars for the ETF itself. Regular hours (what a TV equity chart shows)."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym}_alpaca_5m.json")
    if os.path.exists(p):
        return json.load(open(p))
    kid, ksec = _keys()
    c = httpx.Client(headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec},
                     timeout=90)
    start = (datetime.now(timezone.utc) - timedelta(days=365 * years)).date().isoformat()
    end = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    out, page = [], None
    while True:
        params = {"symbols": sym, "timeframe": "5Min", "feed": "sip", "limit": 10_000,
                  "start": f"{start}T00:00:00Z", "end": f"{end}T23:59:59Z",
                  "adjustment": "all"}
        if page:
            params["page_token"] = page
        r = c.get(f"{DATA}/v2/stocks/bars", params=params)
        if r.status_code != 200:
            print(f"  alpaca HTTP {r.status_code}: {r.text[:100]}", file=sys.stderr)
            break
        j = r.json()
        for b in (j.get("bars") or {}).get(sym, []):
            ms = int(datetime.fromisoformat(b["t"].replace("Z", "+00:00")).timestamp() * 1000)
            out.append([ms, b["o"], b["h"], b["l"], b["c"]])
        page = j.get("next_page_token")
        if not page:
            break
        time.sleep(0.1)
    out.sort()
    json.dump(out, open(p, "w"))
    return out


def windows(sym: str, bars: list[list], w: int = 5000, step: int = 500) -> None:
    """What a short chart window shows — the PAXG lesson, repeated for the Nasdaq."""
    pfs, ns = [], []
    for s in range(0, max(1, len(bars) - w), step):
        tr = run(sym, bars[s:s + w], "zone", True)
        if len(tr) < 2:
            continue
        g = stats(tr, 0.0)
        if g and g["pf"] != float("inf"):
            pfs.append(g["pf"])
            ns.append(g["n"])
    if not pfs:
        return
    srt = sorted(pfs)
    hi20 = sum(1 for p in pfs if p >= 20)
    print(f"    kayan {w:,}-bar pencere ({len(pfs)} adet, medyan {st.median(ns):.0f} trade):"
          f" PF medyan {st.median(pfs):.2f}, max {max(pfs):.1f},"
          f" PF>=20 olan %{100*hi20/len(pfs):.0f}")


def main() -> int:
    print("=" * 118)
    print("BOS TREND CONTINUATION — NASDAQ")
    print("Binance'te Nasdaq-100 ENDEKS perp'i yok; QQQ (ETF) en yakin vekil\n")

    with httpx.Client() as c:
        # 1) Binance perp — what would actually be traded
        bars = fetch(c, "QQQUSDT")
        if len(bars) >= 2000:
            d0 = datetime.fromtimestamp(bars[0][0] / 1000, timezone.utc).date()
            d1 = datetime.fromtimestamp(bars[-1][0] / 1000, timezone.utc).date()
            print(f"### QQQUSDT (Binance perp, 7/24)  {len(bars):,} x 5m bar  ({d0} → {d1})")
            for slt in ("zone", "atr"):
                tr = run("QQQUSDT", bars, slt, True)
                lbl = "Zone SL RR1.5" if slt == "zone" else "ATR SL1.0/TP1.5"
                print(line(f"  {lbl} | brüt", stats(tr, 0.0)))
                print(line(f"  {lbl} | net @10bps", stats(tr, FEE_RT)))
            tr = run("QQQUSDT", bars, "zone", True)
            if tr:
                nets = sorted((t["ret"] - FEE_RT) for t in tr)
                tot = sum(nets)
                if tot > 0 and len(nets) >= 3:
                    print(f"    en iyi 3 trade toplamin %{100*sum(nets[-3:])/tot:.0f}'i")
                windows("QQQUSDT", bars)
            print()

    # 2) QQQ itself — the deep sample (and what TradingView would show)
    qqq = fetch_alpaca_5m("QQQ", years=4)
    if len(qqq) < 5000:
        print(f"QQQ (Alpaca): sadece {len(qqq)} bar — cekilemedi")
        return 1
    d0 = datetime.fromtimestamp(qqq[0][0] / 1000, timezone.utc).date()
    d1 = datetime.fromtimestamp(qqq[-1][0] / 1000, timezone.utc).date()
    print(f"### QQQ (gercek ETF, Alpaca SIP, ABD seansi)  {len(qqq):,} x 5m bar  ({d0} → {d1})")
    for slt in ("zone", "atr"):
        for use_ema in (True, False):
            tr = run("QQQ", qqq, slt, use_ema)
            lbl = ("Zone SL RR1.5" if slt == "zone" else "ATR SL1.0/TP1.5")
            lbl += " + EMA200" if use_ema else " (EMA KAPALI)"
            print(line(f"  {lbl} | brüt", stats(tr, 0.0)))
            print(line(f"  {lbl} | net @2bps", stats(tr, ETF_FEE)))
    tr = run("QQQ", qqq, "zone", True)
    if len(tr) > 10:
        tr.sort(key=lambda t: t["t_out"])
        mid = len(tr) // 2
        print(line("  ilk yari (net)", stats(tr[:mid], ETF_FEE)))
        print(line("  ikinci yari (net)", stats(tr[mid:], ETF_FEE)))
        nets = sorted((t["ret"] - ETF_FEE) for t in tr)
        tot = sum(nets)
        if tot > 0:
            print(f"    en iyi 3 trade toplamin %{100*sum(nets[-3:])/tot:.0f}'i")
        by_y: dict = {}
        for t in tr:
            y = datetime.fromtimestamp(t["t_out"] / 1000, timezone.utc).year
            by_y.setdefault(y, []).append(t)
        print("    yil bazinda (net):")
        for y in sorted(by_y):
            s = stats(by_y[y], ETF_FEE)
            if s:
                print(f"      {y}: n={s['n']:<4d} ort {s['mean_bps']:+7.1f}bps"
                      f"  PF {s['pf']:5.2f}  tot {s['tot_pct']:+7.1f}%")
        windows("QQQ", qqq)
    return 0


if __name__ == "__main__":
    sys.exit(main())
