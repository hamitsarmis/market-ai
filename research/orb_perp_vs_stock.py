"""Did tokenization kill the ORB, or was it never alive?

The Binance-perp backtest says gross +1.7bps (t=+0.42), net -8.2bps. Two very
different worlds produce that number:
  A) the perp is a bad wrapper — basis noise and a crypto spread eat an edge that
     the underlying stock still has. Then the answer is "trade it elsewhere".
  B) the ORB has no edge on the stock either. Then the instrument is innocent and
     the strategy is simply dead — which is also what the literature says
     (research/papers/2026-07-12-orb-intraday-momentum-lit.md).

This runs the IDENTICAL machine (orb_binance.run, imported — not reimplemented)
on the SAME symbols over the SAME dates, fed with the underlying stock's 1m bars
from Alpaca SIP. Backtesting on delayed data is fine; the 15-minute embargo only
ever broke the LIVE bot.

Only the bar source differs. Costs are reported separately per world:
  perp  : 10bps taker RT + real funding (already in the trade file)
  stock : gross only, plus a note — retail equity commission at Alpaca is $0 and
          the spread on these names is ~1-3bps, so the stock's net is roughly its
          gross minus a few bps. If the stock's GROSS is ~0, no cost model saves it.

    backend-core/.venv/bin/python research/orb_perp_vs_stock.py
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
from mss_full_backtest import metrics  # noqa: E402
from orb_binance import ETFS, run  # noqa: E402  (the SAME state machine)
from orb_paper_bot import _keys  # noqa: E402

DATA = "https://data.alpaca.markets"
CACHE = os.path.join(os.path.dirname(__file__), "data", "orb_stock_1m")
PERP_TRADES = os.path.join(os.path.dirname(__file__), "data", "orb_binance_trades.jsonl")

# perp ticker -> underlying US ticker (identical except where Binance renamed)
RENAME = {"BRKB": "BRK.B"}


def fetch_stock_1m(c: httpx.Client, sym: str, start: str, end: str) -> list[list]:
    """1m SIP bars -> the same [t_ms, o, h, l, c, vol] shape orb_binance.run expects."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym}_{start}_{end}.json")
    if os.path.exists(p):
        return json.load(open(p))
    out, page = [], None
    while True:
        params = {"symbols": sym, "timeframe": "1Min", "feed": "sip", "limit": 10_000,
                  "start": start, "end": end}
        if page:
            params["page_token"] = page
        r = c.get(f"{DATA}/v2/stocks/bars", params=params, timeout=60)
        if r.status_code != 200:
            print(f"  {sym}: HTTP {r.status_code} {r.text[:80]}", file=sys.stderr)
            return []
        j = r.json()
        for b in (j.get("bars") or {}).get(sym, []):
            ms = int(datetime.fromisoformat(b["t"].replace("Z", "+00:00")).timestamp() * 1000)
            out.append([ms, b["o"], b["h"], b["l"], b["c"], b["v"]])
        page = j.get("next_page_token")
        if not page:
            break
        time.sleep(0.15)
    out.sort()
    json.dump(out, open(p, "w"))
    return out


def main() -> int:
    perp = [json.loads(l) for l in open(PERP_TRADES)]
    syms = sorted({t["sym"] for t in perp
                   if t["sym"].replace("USDT", "") not in ETFS})
    kid, ksec = _keys()
    c = httpx.Client(headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec})

    rows = []
    stock_all, perp_all = [], []
    for ps in syms:
        base = ps.replace("USDT", "")
        us = RENAME.get(base, base)
        ptr = [t for t in perp if t["sym"] == ps]
        d0 = min(t["date"] for t in ptr)
        d1 = (datetime.fromisoformat(max(t["date"] for t in ptr))
              + timedelta(days=1)).date().isoformat()
        bars = fetch_stock_1m(c, us, f"{d0}T00:00:00Z", f"{d1}T00:00:00Z")
        if len(bars) < 2000:
            print(f"  {us}: {len(bars)} bar — atlandi", file=sys.stderr)
            continue
        # the SAME machine, no funding on a stock
        str_ = run(us, bars, [])
        if len(str_) < 10:
            print(f"  {us}: {len(str_)} trade — atlandi", file=sys.stderr)
            continue
        pm = metrics(ptr, 0.0)
        sm = metrics(str_, 0.0)
        # same-day overlap: did the two worlds even take the same trades?
        pdays = {t["date"] for t in ptr}
        sdays = {t["date"] for t in str_}
        both = pdays & sdays
        agree = 0
        pd = {t["date"]: t for t in ptr}
        sd = {t["date"]: t for t in str_}
        for d in both:
            if pd[d]["dir"] == sd[d]["dir"]:
                agree += 1
        rows.append((ps, us, pm, sm, len(both), agree, len(pdays), len(sdays)))
        stock_all += str_
        perp_all += ptr
        print(f"  {us}: perp {len(ptr)} trade / hisse {len(str_)} trade "
              f"({len(both)} ayni gun, {agree} ayni yon)", file=sys.stderr, flush=True)

    print("=" * 104)
    print("ORB — AYNI MAKINE, IKI DUNYA: Binance tokenize perp vs gercek ABD hissesi")
    print("(ayni semboller, ayni tarihler, ayni kurallar; sadece bar kaynagi farkli)\n")
    print(f"{'sembol':10s} | {'PERP (brut)':>26s} | {'HISSE (brut)':>26s} | {'gun ortak':>9s} {'yon ayni':>9s}")
    print("-" * 104)
    for ps, us, pm, sm, both, agree, npd, nsd in sorted(rows, key=lambda r: -r[3]["mean_bps"]):
        print(f"{us:10s} | n={pm['n']:<4d} {pm['mean_bps']:+7.1f}bps t={pm['t']:+5.2f} "
              f"| n={sm['n']:<4d} {sm['mean_bps']:+7.1f}bps t={sm['t']:+5.2f} "
              f"| {both:4d}/{npd:<4d} {100*agree/max(1,both):7.0f}%")

    print("\n" + "=" * 104)
    pg, sg = metrics(perp_all, 0.0), metrics(stock_all, 0.0)
    pn = metrics([{**t, "ret": t["ret_net"]} for t in perp_all], 0.0)
    sn = metrics(stock_all, 5e-4)          # hisse: ~5bps spread+komisyon varsayimi
    for lbl, m in (("PERP  brut", pg), ("PERP  net (10bps+funding)", pn),
                   ("HISSE brut", sg), ("HISSE net (~5bps spread)", sn)):
        if m:
            print(f"  {lbl:26s} n={m['n']:<5d} ort {m['mean_bps']:+7.1f}bps  PF {m['pf']:4.2f}"
                  f"  win {100*m['win']:3.0f}%  t={m['t']:+5.2f}  maxDD {m['mdd_pp']:5.1f}pp")
    print("\n  KARAR:")
    if sg and sg["t"] > 2.0:
        print("   Hissede brut edge VAR (t>2) ama perp'te yok -> enstruman sucu; baska yerde islet.")
    elif sg and abs(sg["t"]) <= 2.0:
        print("   Hissede de brut edge YOK (|t|<=2) -> enstruman masum, STRATEJI olu.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
