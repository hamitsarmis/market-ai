"""One table for everything this project has traded or measured.

Two worlds, kept strictly apart, because mixing them is how a backtest becomes a
promise:

  FORWARD — what the live shadow bots have actually logged since their anchor
            dates. Untouched by any fitting. This is the only evidence that counts,
            and there is almost none of it yet, which is itself the honest headline.

  BACKTEST — what each strategy measured on history. Every one of these numbers has
            been looked at many times; they are hypotheses, not results.

Per row: n, win rate, mean bps, profit factor, per-trade Sharpe, annualized daily
Sharpe (all-days zero-fill, sqrt(365) for the 24/7 perps, sqrt(252) for the US
session strategies), max drawdown (additive percentage points AND compounded), and
the t-stat. Where a strategy opens many positions on the same day (ORB, gap fade),
a DAY-CLUSTERED t is shown too — the pooled t treats ~40 same-beta positions opened
minutes apart as independent draws and is inflated by roughly sqrt(trades/day).

Gross and net are both shown. Net includes the fee each strategy actually pays, and
funding where the instrument charges it. Slippage is NOT modeled anywhere, so every
net figure here is an optimistic bound.

    backend-core/.venv/bin/python research/trade_report.py            # table
    backend-core/.venv/bin/python research/trade_report.py --trades   # + every trade
    backend-core/.venv/bin/python research/trade_report.py --csv out.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

D = os.path.join(os.path.dirname(__file__), "data")
PUMP = "/home/kali/pump_detector/xau"


# ---------------------------------------------------------------- metrics

def stats(rets: list[float], days: list[str] | None = None,
          cal: int = 365) -> dict | None:
    """rets are FRACTIONS (0.01 = 1%). days = the UTC/ET date of each exit."""
    n = len(rets)
    if n < 1:
        return None
    wins = [r for r in rets if r > 0]
    losses = [-r for r in rets if r < 0]
    mean = st.mean(rets)
    sd = st.stdev(rets) if n > 1 else 0.0

    eq = peak = mdd = 0.0
    eqc = peakc = 1.0
    mddc = 0.0
    for r in rets:
        eq += r
        eqc *= (1 + r)
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
        peakc = max(peakc, eqc)
        mddc = max(mddc, 1 - eqc / peakc)

    out = {
        "n": n,
        "win": len(wins) / n,
        "mean_bps": 1e4 * mean,
        "tot_pct": 100 * sum(rets),
        "pf": (sum(wins) / sum(losses)) if losses else (float("inf") if wins else 0.0),
        "sharpe_trade": mean / sd if sd else 0.0,
        "t": mean / (sd / math.sqrt(n)) if sd and n > 1 else 0.0,
        "mdd_pp": 100 * mdd,
        "mdd_comp": 100 * mddc,
        "sharpe_ann": None,
        "t_clust": None,
    }
    if days:
        by_day: dict = defaultdict(float)
        for d, r in zip(days, rets):
            by_day[d] += r
        # annualized daily Sharpe: zero-fill the calendar so idle days count
        ds = sorted(by_day)
        if len(ds) >= 2:
            d0 = datetime.fromisoformat(ds[0]).date()
            d1 = datetime.fromisoformat(ds[-1]).date()
            series, cur = [], d0
            while cur <= d1:
                if cal == 252 and cur.weekday() >= 5:
                    cur += timedelta(days=1)
                    continue
                series.append(by_day.get(cur.isoformat(), 0.0))
                cur += timedelta(days=1)
            if len(series) >= 2 and st.stdev(series):
                out["sharpe_ann"] = st.mean(series) / st.stdev(series) * math.sqrt(cal)
        # day-clustered t: average each day into one observation
        obs = [st.mean([r for d2, r in zip(days, rets) if d2 == d])
               for d in sorted(set(days))]
        if len(obs) >= 2 and st.stdev(obs):
            out["t_clust"] = st.mean(obs) / (st.stdev(obs) / math.sqrt(len(obs)))
    return out


def row(name: str, s: dict | None, note: str = "") -> str:
    if not s:
        return f"  {name:26s} {'trade yok':>8s}"
    pf = "  inf" if s["pf"] == float("inf") else f"{s['pf']:5.2f}"
    sa = f"{s['sharpe_ann']:+6.2f}" if s["sharpe_ann"] is not None else "     —"
    tc = f"{s['t_clust']:+6.2f}" if s["t_clust"] is not None else "     —"
    return ("  {:26s} {:>4d} {:>5.0f}% {:>+9.1f} {:>6s} {:>+7.2f} {:>6s} {:>+7.2f} {:>6s}"
            " {:>7.1f} {:>7.1f}  {}".format(
                name, s["n"], 100 * s["win"], s["mean_bps"], pf, s["sharpe_trade"],
                sa, s["t"], tc, s["mdd_pp"], s["mdd_comp"], note))


HDR = ("  {:26s} {:>4s} {:>6s} {:>9s} {:>6s} {:>7s} {:>6s} {:>7s} {:>6s} {:>7s} {:>7s}"
       .format("strateji", "n", "win", "ort bps", "PF", "Shp/tr", "Shp/yr",
               "t", "t-küme", "maxDD", "DD-bil"))


# ---------------------------------------------------------------- loaders

def jl(path: str) -> list[dict]:
    out = []
    if not os.path.exists(path):
        return out
    for ln in open(path):
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue                       # torn tail: skip, never wedge
    return out


def forward() -> list[tuple]:
    """(label, trades[{ret, date, sym, ...}], fee_frac, calendar)"""
    out = []

    # metals-flip-shadow — XAU/XAG/XPT 15m flip-close (Binance perps, 24/7)
    tr = [r for r in jl(os.path.join(D, "metals_flip_log.jsonl")) if r.get("event") == "trade"]
    out.append(("metals-flip-shadow", [
        {"ret": r["ret_bps"] / 1e4, "net": r["net10_bps"] / 1e4, "sym": r["sym"],
         "tag": r["tag"], "date": datetime.fromtimestamp(r["t_out"] / 1000, timezone.utc)
         .date().isoformat(), "hold": r["hold_min"]} for r in tr], 365))

    # mss-shadow — US100/US500 5m (Yahoo futures; fee not charged: no venue)
    tr = [r for r in jl(os.path.join(D, "mss_paper_log.jsonl")) if r.get("event") == "trade"]
    out.append(("mss-shadow (US100/500)", [
        {"ret": r["ret_bps"] / 1e4, "net": (r["ret_bps"] - 10) / 1e4,
         "sym": r.get("sym", "US100"), "tag": r["tag"],
         "date": datetime.fromtimestamp(r["t_out"] / 1000, timezone.utc).date().isoformat(),
         "hold": int((r["t_out"] - r["t_in"]) / 60000)} for r in tr], 365))

    # gapfade-shadow — S&P100 ∩ Binance
    tr = [r for r in jl(os.path.join(D, "gapfade_log.jsonl")) if r.get("event") == "trade"]
    out.append(("gapfade-shadow", [
        {"ret": r["ret_verified_bps"] / 1e4, "net": r["net_verified_bps"] / 1e4,
         "sym": r["sym"], "tag": "abort" if r.get("aborted") else "eod",
         "date": r["date"], "hold": None} for r in tr], 252))

    # ORB paper bot (Alpaca) — shelved; it never filled an order
    tr = [r for r in jl(os.path.join(D, "orb_paper_log.jsonl"))
          if r.get("event") in ("fill", "trade", "closed")]
    out.append(("orb-paper (RAFTA)", [], 252))

    # news bots — trigger only inside the 08:30/14:00 ET windows
    for lbl, p in (("xau-news-bot", os.path.join(PUMP, "xau_news_bot_log.jsonl")),
                   ("xag-news-bot", os.path.join(PUMP, "news_bot_log.jsonl"))):
        tr = [r for r in jl(p) if r.get("type") in ("exit", "trade", "closed")]
        out.append((lbl, [], 365))
    return out


def backtests() -> list[tuple]:
    out = []

    # Session Sweep & MSS — 8 commodity perps, 5m, full Binance history
    tr = jl(os.path.join(D, "mss_full_trades.jsonl"))
    out.append(("MSS 5m (metal/enerji)", [
        {"ret": t["ret_bps_gross"] / 1e4, "net": t["ret_bps_net"] / 1e4,
         "sym": t["sym"], "tag": t["tag"], "date": t["t_out"][:10],
         "hold": t["hold_min"]} for t in tr], 365))

    # ORB — Binance tokenized equity perps (post-fix)
    tr = jl(os.path.join(D, "orb_binance_trades.jsonl"))
    ETF = {"SPY", "QQQ", "IWM", "SOXL", "TQQQ", "SQQQ", "UVXY", "XLE", "XBI", "URNM",
           "EWZ", "EWY", "EWJ", "EWT", "DRAM", "SNXX", "STXX", "KORU", "SKHY",
           "SPCX", "BSP", "KSTR", "INTW", "FWDI", "BNC", "QNTX", "CBRS", "MVLL"}
    stocks = [t for t in tr if t["sym"].replace("USDT", "") not in ETF]
    out.append(("ORB (Binance hisse perp)", [
        {"ret": t["ret"], "net": t["ret_net"], "sym": t["sym"], "tag": t["tag"],
         "date": t["date"], "hold": t["hold_min"]} for t in stocks], 252))

    # Gap fade, S&P 100 — THE HYPOTHESIS gapfade-shadow is now testing forward.
    # Net here charges 10bps fee + 4bps measured slippage (the liquid Binance names).
    tr = jl(os.path.join(D, "gapfade_sp100_trades.jsonl"))
    out.append(("Gap fade (S&P100) ★", [
        {"ret": t["ret"], "net": t["ret"] - 14e-4, "sym": t["sym"], "tag": "eod",
         "date": t["date"], "hold": None} for t in tr], 252))

    # Gap fade on Binance's OWN roster — the same rule, the wrong population.
    tr = jl(os.path.join(D, "gapfade_trades.jsonl"))
    idio = [t for t in tr if t["dir"] == -1 and t.get("n_gappers", 99) <= 3]
    out.append(("Gap fade (Binance roster)", [
        {"ret": t["ret"], "net": t["ret_net"], "sym": t["sym"], "tag": "eod",
         "date": t["date"], "hold": None} for t in idio], 252))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trades", action="store_true", help="her trade'i tek tek yaz")
    ap.add_argument("--csv", help="tum trade'leri CSV'ye yaz")
    a = ap.parse_args()

    all_rows = []
    print("=" * 118)
    print("ILERI ORNEKLEM (canli shadow botlar) — hicbir fit yok, tek gecerli kanit")
    print("=" * 118)
    print(HDR)
    for lbl, tr, cal in forward():
        rets = [t["ret"] for t in tr]
        nets = [t["net"] for t in tr]
        days = [t["date"] for t in tr]
        if tr:
            print(row(lbl + " brüt", stats(rets, days, cal)))
            print(row(lbl + " net", stats(nets, days, cal)))
        else:
            print(row(lbl, None))
        all_rows += [{**t, "kaynak": "ILERI", "strateji": lbl} for t in tr]

    print("\n" + "=" * 118)
    print("BACKTEST (gecmis) — cok kez bakildi; hipotez, sonuc degil")
    print("=" * 118)
    print(HDR)
    for lbl, tr, cal in backtests():
        rets = [t["ret"] for t in tr]
        nets = [t["net"] for t in tr]
        days = [t["date"] for t in tr]
        print(row(lbl + " brüt", stats(rets, days, cal)))
        print(row(lbl + " net", stats(nets, days, cal)))
        all_rows += [{**t, "kaynak": "BACKTEST", "strateji": lbl} for t in tr]

    print("\nnotlar:")
    print("  · net = brüt − fee (10bps taker RT) − funding (perp'lerde gerçek tarihçe)")
    print("  · SLIPAJ HIÇBIR YERDE MODELLENMEDI → tüm net'ler iyimser üst sınır")
    print("  · Shp/yr: günlük P&L, boş günler sıfırla dolduruldu; perp 24/7 → √365, ABD seansı → √252")
    print("  · t-küme: aynı gün açılan pozisyonlar tek gözlem sayılır (havuz t'si şişiktir)")
    print("  · maxDD: trade başına 1 birim, aditif (pp) ve bileşik (%)")

    if a.trades:
        print("\n" + "=" * 118)
        print("TRADE TRADE")
        print("=" * 118)
        for src in ("ILERI", "BACKTEST"):
            rows = [r for r in all_rows if r["kaynak"] == src]
            if not rows:
                continue
            print(f"\n### {src}")
            print(f"  {'tarih':11s} {'strateji':26s} {'sembol':10s} {'çıkış':6s}"
                  f" {'brüt bps':>9s} {'net bps':>8s} {'tutuş':>7s}")
            for r in sorted(rows, key=lambda x: x["date"]):
                h = f"{r['hold']}dk" if r.get("hold") else "—"
                print(f"  {r['date']:11s} {r['strateji']:26s} {r['sym']:10s} {r['tag']:6s}"
                      f" {1e4*r['ret']:+9.1f} {1e4*r['net']:+8.1f} {h:>7s}")

    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["kaynak", "strateji", "tarih", "sembol", "cikis",
                        "brut_bps", "net_bps", "tutus_dk"])
            for r in sorted(all_rows, key=lambda x: (x["kaynak"], x["date"])):
                w.writerow([r["kaynak"], r["strateji"], r["date"], r["sym"], r["tag"],
                            round(1e4 * r["ret"], 1), round(1e4 * r["net"], 1),
                            r.get("hold") or ""])
        print(f"\nCSV: {a.csv}  ({len(all_rows)} trade)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
