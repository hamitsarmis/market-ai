"""Does moving the stop to breakeven rescue the ORB? Measured, both worlds.

The baseline structure: 80% of trades stop out at ~-56bps, 20% ride to 15:55 for
~+227bps. Gross expectancy is therefore a coin flip (t=+0.5) and the 10bps taker
fee sinks it. A breakeven stop is the obvious repair — it turns a losing trade
that first went our way into a scratch. But in a lottery-ticket structure it can
also do the opposite: the winners it kicks out at zero ARE the payoff.

PRE-REGISTERED grid (decided before any result was seen):
  be_trigger in {none, 0.5R, 1.0R, 1.5R, 2.0R}  x  {perp, stock}
  Nothing else changes. 10 cells, 8 of them new looks at data this project has
  already examined many times — a positive cell here is a CANDIDATE, not a result.
  A "breakeven" exit is not free: it still pays the round-trip fee, so it books
  -10bps on the perp, not 0.

CONVENTION (conservative, anti-lookahead): on any bar the ORIGINAL/current stop is
checked FIRST. Arming only takes effect from the NEXT bar — within the arming bar
we cannot know whether price hit the trigger before or after retracing to entry,
so we never let the arm rescue the very bar that armed it. This makes the BE
variant look no better than it is.

    backend-core/.venv/bin/python research/orb_breakeven.py
"""

from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time as dtime, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from mss_full_backtest import metrics, sharpe_annual  # noqa: E402
from orb_binance import (ATR_DAYS, ETFS, FEE_RT, FLATTEN_AT, OR_CLOSE, OR_OPEN,
                         STOP_ATR_FRAC, atr_series, run, sessions)  # noqa: E402

PERP_CACHE = os.path.join(os.path.dirname(__file__), "data", "orb_binance_1m")
STOCK_CACHE = os.path.join(os.path.dirname(__file__), "data", "orb_stock_1m")
PERP_TRADES = os.path.join(os.path.dirname(__file__), "data", "orb_binance_trades.jsonl")
GRID = [None, 0.5, 1.0, 1.5, 2.0]


def run_be(sym: str, bars: list[list], funding: list, be: float | None) -> list[dict]:
    """orb_binance.run() + an optional breakeven stop armed at MFE >= be*R.

    be=None must reproduce orb_binance.run() EXACTLY — asserted in main()."""
    S = sessions(bars)
    days = sorted(S)
    atr = atr_series([(d, S[d]["sess"]) for d in days])
    fund = sorted(funding)
    trades = []

    for d in days:
        orb, day = S[d]["or"], S[d]["day"]
        if len(orb) < 3 or len(day) < 60 or d not in atr:
            continue
        a = atr[d]
        if a <= 0:
            continue
        o, c = orb[0][1], orb[-1][4]
        if o == c:
            continue
        d_ = 1 if c > o else -1
        level = max(b[2] for b in orb) if d_ > 0 else min(b[3] for b in orb)
        R = STOP_ATR_FRAC * a

        pos = None
        armed = False
        for i, b in enumerate(day):
            ms, bo, bh, bl, bc = b[0], b[1], b[2], b[3], b[4]
            if pos is None:
                hit = (bh >= level) if d_ > 0 else (bl <= level)
                if hit:
                    entry = bo if ((d_ > 0 and bo > level) or (d_ < 0 and bo < level)) else level
                    pos = {"entry": entry, "i": i, "t_in": ms, "sl": entry - d_ * R}
                    armed = False
            if pos is not None:
                sl = pos["sl"]                       # current stop (BE if armed)
                hit_sl = (bl <= sl) if d_ > 0 else (bh >= sl)
                if hit_sl:
                    tag = "be" if armed else "sl"
                    trades.append(_close(sym, d, d_, pos, sl, tag, ms, R, a, level, fund))
                    pos = None
                    break
                if be is not None and not armed:     # arm for the NEXT bar only
                    mfe = d_ * ((bh if d_ > 0 else bl) - pos["entry"])
                    if mfe >= be * R:
                        pos["sl"] = pos["entry"]
                        armed = True
        if pos is not None:
            last = day[-1]
            trades.append(_close(sym, d, d_, pos, last[1], "eod", last[0], R, a, level, fund))
    return trades


def _close(sym, d, d_, pos, px, tag, t_out, R, a, level, fund) -> dict:
    e = pos["entry"]
    ret = d_ * (px - e) / e
    f = sum(r for ts, r in fund if pos["t_in"] < ts <= t_out)
    return {"sym": sym, "date": str(d), "dir": d_, "tag": tag, "entry": e, "exit": px,
            "sl": pos["sl"], "R_bps": round(1e4 * R / e, 1), "t_in": pos["t_in"],
            "t_out": t_out, "hold_min": int((t_out - pos["t_in"]) / 60000),
            "ret": ret, "funding": -d_ * f, "ret_net": ret - FEE_RT - d_ * f}


def load_perp() -> dict:
    perp = [json.loads(l) for l in open(PERP_TRADES)]
    syms = sorted({t["sym"] for t in perp if t["sym"].replace("USDT", "") not in ETFS})
    out = {}
    for s in syms:
        p = os.path.join(PERP_CACHE, f"{s}.json")
        if os.path.exists(p):
            out[s] = json.load(open(p))
    return out


def load_stock() -> dict:
    out = {}
    for f in sorted(os.listdir(STOCK_CACHE)) if os.path.isdir(STOCK_CACHE) else []:
        if not f.endswith(".json"):
            continue
        sym = f.split("_")[0]
        bars = json.load(open(os.path.join(STOCK_CACHE, f)))
        if len(bars) >= 2000:
            out[sym] = bars
    return out


def row(lbl: str, tr: list[dict], fee: bool) -> str:
    series = [{**t, "ret": (t["ret_net"] if fee else t["ret"])} for t in tr]
    m = metrics(series, 0.0)
    if not m:
        return f"  {lbl:16s} n<2"
    sa, _ = sharpe_annual(series, 0.0)
    tags = defaultdict(int)
    for t in tr:
        tags[t["tag"]] += 1
    return ("  {:16s} n={:<5d} ort {:+7.1f}bps  PF {:4.2f}  win {:3.0f}%  t={:+5.2f}"
            "  Shp {:+5.2f}  maxDD {:5.1f}pp  | sl {:<4d} be {:<4d} eod {:<4d}".format(
                lbl, m["n"], m["mean_bps"], m["pf"], 100 * m["win"], m["t"], sa or 0,
                m["mdd_pp"], tags["sl"], tags["be"], tags["eod"]))


def main() -> int:
    worlds = {"PERP": (load_perp(), True), "HISSE": (load_stock(), False)}
    print("=" * 118)
    print("ORB + BREAKEVEN STOP — on-kayitli grid (BE tetigi = MFE >= X*R), iki dunya")
    print("BE cikisi bedava degil: fee'yi yine oder (perp'te -10bps, sifir degil)")
    print("~57. bakis ayni veriye: pozitif hucre ADAY'dir, sonuc degil\n")

    for wname, (bars_by_sym, is_perp) in worlds.items():
        if not bars_by_sym:
            print(f"{wname}: veri yok\n")
            continue
        print(f"### {wname} ({len(bars_by_sym)} sembol)")
        cells = {}
        for be in GRID:
            allt = []
            for sym, bars in bars_by_sym.items():
                allt += run_be(sym, bars, [], be)
            allt.sort(key=lambda t: t["t_out"])
            cells[be] = allt
        # fidelity: be=None must reproduce the canonical machine
        base = cells[None]
        canon = []
        for sym, bars in bars_by_sym.items():
            canon += run(sym, bars, [])
        canon.sort(key=lambda t: t["t_out"])
        assert len(base) == len(canon), f"{wname}: BE-baseline {len(base)} != kanonik {len(canon)}"
        for a, b in zip(base, canon):
            assert abs(a["ret"] - b["ret"]) < 1e-12 and a["t_in"] == b["t_in"], \
                f"{wname}: baseline kanonik makineyi yeniden uretmiyor"
        print("  [dogrulama] be=None kanonik makineyi trade-trade yeniden uretti "
              f"({len(base)} trade) ✓")

        for be in GRID:
            lbl = "baseline" if be is None else f"BE @ {be}R"
            print(row(lbl + " brut", cells[be], fee=False))
            if is_perp:
                print(row(lbl + " net", cells[be], fee=True))
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
