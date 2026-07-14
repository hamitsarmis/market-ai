"""The gap fade where it belongs: S&P 100 names that Binance actually lists.

THE CHAIN SO FAR, all measured:
  1. The rule reproduces its claim on its own ground — S&P 100, 2024-07 → 2026-07:
     +79.5bps/trade, pooled t=+2.84, DAY-CLUSTERED t=+2.69 (the honest one).
  2. On Binance's full roster over the same calendar it loses -262bps (t=-3.21).
  3. The instrument is innocent: the perp's gap matches the stock's gap to 0.14pp
     (37/37 within 1pp) and the identical rule on the real stock loses the same
     -265.8bps. The difference is the ROSTER, not the wrapper and not the period.

Binance's roster is crypto-proxy and AI-momentum heavy (COIN, CRCL, HOOD, MSTR,
NBIS, ARM, MRVL, FLNC, RKLB) — names whose +5% gaps CONTINUE. But Binance also
lists a large slice of the S&P 100, and those are the names the edge was measured
on. This runs the strategy on that intersection, priced off the PERP (what we would
actually trade, with free real-time data and no broker).

Cells:
  A) S&P100 ∩ Binance, priced on the PERP    <- the tradable thing
  B) the same events priced on the STOCK     <- fidelity: does the perp cost us?
  C) Binance names NOT in the S&P 100        <- the control that must be negative,
                                                 else the split is a story, not a filter
Costs on the perp: 10bps taker RT + real funding. Slippage not modeled; a 5% gapper
opens on a violent tape, so treat the net as an optimistic bound, not a promise.

HONESTY. The intersection is a UNIVERSE FILTER chosen after seeing that the full
roster failed. That is a post-hoc split, and post-hoc splits are how backtests lie.
It has one defence and it is worth stating plainly: the S&P 100 was the ORIGINAL
universe of the claim, not a subset discovered in this data. The filter restores the
population the edge was measured on rather than inventing a new one. The day-
clustered t and the small n are reported so the reader can discount accordingly.

    backend-core/.venv/bin/python research/gapfade_intersect.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100  # noqa: E402
from gapfade_sp100 import clustered_t  # noqa: E402
from gapfade_verify import stock_day  # noqa: E402
from mss_full_backtest import metrics  # noqa: E402
from orb_binance import FEE_RT  # noqa: E402
from orb_paper_bot import _keys  # noqa: E402

TRADES = os.path.join(os.path.dirname(__file__), "data", "gapfade_trades.jsonl")
SP = set(SP100)


def show(lbl: str, tr: list[dict], fee: bool) -> None:
    if len(tr) < 2:
        print(f"\n{lbl}\n  n={len(tr)} — yetersiz")
        return
    series = [{**t, "ret": (t["ret_net"] if fee else t["ret"])} for t in tr]
    m = metrics(series, 0.0)
    ct, nd = clustered_t([{**t, "ret": (t["ret_net"] if fee else t["ret"]),
                           "date": t["date"]} for t in tr])
    syms = defaultdict(float)
    for t in tr:
        syms[t["sym"]] += (t["ret_net"] if fee else t["ret"])
    pos = sum(1 for v in syms.values() if v > 0)
    print(f"\n{lbl}")
    print(f"  n={m['n']:<3d} ort {m['mean_bps']:+8.1f}bps  PF {m['pf']:5.2f}  win {100*m['win']:3.0f}%"
          f"  maxDD {m['mdd_pp']:5.1f}pp")
    print(f"  t havuz {m['t']:+.2f}   |   t GUN-KUMELENMIS {ct:+.2f}  ({nd} gun)   |   "
          f"pozitif sembol {pos}/{len(syms)}")


def main() -> int:
    tr = [json.loads(l) for l in open(TRADES)]
    idio = [t for t in tr if t["dir"] == -1 and t.get("n_gappers", 99) <= 3]

    inn = [t for t in idio if t["sym"].replace("USDT", "") in SP]
    out = [t for t in idio if t["sym"].replace("USDT", "") not in SP]

    listed = sorted({s.replace("USDT", "") for s in
                     {t["sym"] for t in tr}} & SP)
    print("=" * 96)
    print("GAP FADE — S&P100 ∩ BINANCE (dogru strateji, dogru populasyon, bedava veri)")
    print(f"Binance'te listeli olup S&P100'de olan ve gap olayi ureten: {len(listed)} sembol")
    print(f"  {', '.join(listed)}")
    print(f"\nolaylar: {len(inn)} S&P100-ici  |  {len(out)} S&P100-disi\n")

    show("A) S&P100 ∩ Binance — PERP fiyatiyla, BRUT", inn, fee=False)
    show("A) S&P100 ∩ Binance — PERP fiyatiyla, NET (10bps + funding)", inn, fee=True)

    # B) ayni olaylar, gercek hisse fiyatiyla
    kid, ksec = _keys()
    c = httpx.Client(headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec}, timeout=60)
    stock = []
    for t in inn:
        sd = stock_day(c, t["sym"].replace("USDT", ""), t["date"])
        if sd:
            stock.append({**t, "ret": sd["ret_short"], "ret_net": sd["ret_short"] - 5e-4})
    show("B) ayni olaylar — GERCEK HISSE fiyatiyla, BRUT", stock, fee=False)

    show("C) KONTROL: Binance'in S&P100-disi isimleri (BRUT)", out, fee=False)

    if inn:
        print("\nTRADE LISTESI (A — S&P100 ∩ Binance, perp):")
        for t in sorted(inn, key=lambda x: x["date"]):
            print(f"  {t['date']}  {t['sym']:10s} gap {t['gap']:+6.2f}%  gapper={t['n_gappers']}"
                  f"  brut {1e4*t['ret']:+8.1f}bps  net {1e4*t['ret_net']:+8.1f}bps")

    if inn and out:
        mi = metrics([{**t, "ret": t["ret"]} for t in inn], 0.0)
        mo = metrics([{**t, "ret": t["ret"]} for t in out], 0.0)
        print(f"\nAYRIM: S&P100-ici {mi['mean_bps']:+.1f}bps  vs  S&P100-disi {mo['mean_bps']:+.1f}bps"
              f"   fark {mi['mean_bps']-mo['mean_bps']:+.1f}bps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
