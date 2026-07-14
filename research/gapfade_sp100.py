"""The gap fade on its OWN universe (S&P 100), out of the Binance sample.

WHAT WE KNOW SO FAR.
  - On Binance's 117 tokenized equity perps (Feb–Jul 2026) the registered gap-up
    fade loses -262bps/trade (t=-3.21).
  - That is NOT the instrument's fault: the perp's gap matches the real stock's
    gap to a median 0.14pp (37/37 within 1pp), and the identical rule on the REAL
    stock over the same events loses -265.8bps (t=-3.24).
  - And it is NOT an out-of-sample period effect: the original backtest's window
    starts 2024-07-10 (research/.cache_orb_universe.json), so Feb–Jul 2026 is
    already INSIDE the 2-year sample that produced +73.9bps.

So the only remaining explanation is POPULATION: Binance lists a crypto- and
AI-momentum-heavy roster (COIN, CRCL, HOOD, MSTR, MU, NBIS, ARM, MRVL, RKLB...),
where a +5% gap CONTINUES. The claim was made on the S&P 100. This tests it there.

TWO QUESTIONS, both answered with real Alpaca SIP data, nothing tuned:
  A) FIDELITY — does this port reproduce the claim on its own ground? Run the rule
     on the S&P 100 over the FULL 2024-07-10 → 2026-07-10 window. It should land
     near +73.9bps/trade, t≈+2.5, ~62 symbols. If it does not, my port of the rule
     is wrong and every conclusion drawn from it is void.
  B) POPULATION — run the SAME rule on the S&P 100 over the SAME dates as the
     Binance test (2026-01-28 → 2026-07-14). Same calendar, different roster.
       S&P100 positive there  -> the edge is real but Binance's universe cannot
                                 carry it: right strategy, wrong stocks.
       S&P100 negative there  -> the +73.9bps is carried by the OTHER 19 months
                                 and the strategy is dead going forward.

METHOD. Two stages so this costs minutes, not hours:
  1. daily bars for the whole universe -> every (symbol, day) with gap >= +5%, and
     the count of gappers that day (the idiosyncrasy filter needs the full roster).
  2. 1-minute bars for ONLY those event days -> the 09:30 open and the 15:55 price,
     which is what the rule actually trades.

STATISTICS. The pooled t-stat treats same-day trades as independent, which they are
not — the review of orb_binance.py confirmed this inflates t. So a DAY-CLUSTERED t
is reported alongside: average the day's trades into one observation, then test
across days. That is the number to believe.

    backend-core/.venv/bin/python research/gapfade_sp100.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100  # noqa: E402
from mss_full_backtest import metrics  # noqa: E402
from orb_paper_bot import _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
DATA = "https://data.alpaca.markets"
CACHE = os.path.join(os.path.dirname(__file__), "data", "gapfade_sp100")

GAP_MIN = 0.05
GAP_IDIO_MAX = 3
OPEN_T, CLOSE_T, SESS_END = dtime(9, 30), dtime(15, 55), dtime(16, 0)

FULL_START, FULL_END = "2024-07-10", "2026-07-10"      # the original 2y window
BIN_START, BIN_END = "2026-01-28", "2026-07-14"        # the Binance test window


def client() -> httpx.Client:
    kid, ksec = _keys()
    return httpx.Client(headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec},
                        timeout=90)


def daily(c: httpx.Client, syms: list[str], start: str, end: str) -> dict:
    """{sym: [(date, open, close)]} — one paged request for the whole roster."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"daily_{start}_{end}.json")
    if os.path.exists(p):
        return json.load(open(p))
    out: dict = defaultdict(list)
    page = None
    while True:
        params = {"symbols": ",".join(syms), "timeframe": "1Day", "feed": "sip",
                  "limit": 10_000, "start": f"{start}T00:00:00Z", "end": f"{end}T23:59:59Z",
                  "adjustment": "all"}
        if page:
            params["page_token"] = page
        r = c.get(f"{DATA}/v2/stocks/bars", params=params)
        if r.status_code != 200:
            print(f"daily HTTP {r.status_code}: {r.text[:120]}", file=sys.stderr)
            break
        j = r.json()
        for sym, bars in (j.get("bars") or {}).items():
            for b in bars:
                d = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET).date()
                out[sym].append((d.isoformat(), b["o"], b["c"]))
        page = j.get("next_page_token")
        if not page:
            break
        time.sleep(0.1)
    for s in out:
        out[s].sort()
    json.dump(out, open(p, "w"))
    return out


def event_prices(c: httpx.Client, sym: str, d: str) -> dict | None:
    """09:30 open and 15:55 price for one event day (1m SIP bars)."""
    p = os.path.join(CACHE, f"{sym}_{d}.json")
    if os.path.exists(p):
        j = json.load(open(p))
        return j or None
    d1 = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    r = c.get(f"{DATA}/v2/stocks/bars", params={
        "symbols": sym, "timeframe": "1Min", "feed": "sip", "limit": 10_000,
        "start": f"{d}T00:00:00Z", "end": f"{d1}T00:00:00Z"})
    out = {}
    if r.status_code == 200:
        op = px = None
        for b in (r.json().get("bars") or {}).get(sym, []):
            t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET).time()
            if t == OPEN_T:
                op = b["o"]
            if t == CLOSE_T:
                px = b["o"]
        if op and px:
            out = {"open": op, "exit": px, "ret_short": -(px - op) / op}
    json.dump(out, open(p, "w"))
    return out or None


def clustered_t(trades: list[dict]) -> tuple[float, int]:
    """Average each DAY's trades into one observation, then t across days.
    Same-day cross-symbol trades share the market factor; treating them as
    independent inflates t (confirmed finding of the orb_binance review)."""
    by_day: dict = defaultdict(list)
    for t in trades:
        by_day[t["date"]].append(t["ret"])
    obs = [st.mean(v) for v in by_day.values()]
    if len(obs) < 2:
        return 0.0, len(obs)
    m, sd = st.mean(obs), st.stdev(obs)
    return (m / (sd / math.sqrt(len(obs))) if sd else 0.0), len(obs)


def run_window(c: httpx.Client, dd: dict, lo: str, hi: str, label: str) -> list[dict]:
    # gaps + gapper counts over the WHOLE roster
    gaps: dict = defaultdict(list)
    for sym, rows in dd.items():
        for i in range(1, len(rows)):
            d, o, _ = rows[i]
            pc = rows[i - 1][2]
            if not (lo <= d <= hi) or not pc:
                continue
            g = o / pc - 1
            if g >= GAP_MIN:
                gaps[d].append((sym, g))

    trades = []
    for d in sorted(gaps):
        n = len(gaps[d])
        if n > GAP_IDIO_MAX:
            continue
        for sym, g in gaps[d]:
            px = event_prices(c, sym, d)
            if not px:
                continue
            trades.append({"sym": sym, "date": d, "gap": 100 * g,
                           "ret": px["ret_short"], "t_out": d, "n_gappers": n})
    trades.sort(key=lambda t: t["date"])
    return trades


def report(label: str, trades: list[dict]) -> None:
    if len(trades) < 2:
        print(f"\n{label}: n={len(trades)} — yetersiz")
        return
    for t in trades:
        t["t_out"] = int(datetime.fromisoformat(t["date"]).timestamp() * 1000)
    m = metrics(trades, 0.0)
    ct, ndays = clustered_t(trades)
    syms = defaultdict(list)
    for t in trades:
        syms[t["sym"]].append(t["ret"])
    pos = sum(1 for v in syms.values() if sum(v) > 0)
    print(f"\n{label}")
    print(f"  n={m['n']}  ort {m['mean_bps']:+7.1f}bps  PF {m['pf']:.2f}  win {100*m['win']:.0f}%"
          f"  maxDD {m['mdd_pp']:.1f}pp")
    print(f"  t (havuz, sisirilmis)  = {m['t']:+.2f}")
    print(f"  t (GUN-KUMELENMIS)     = {ct:+.2f}   <- inanilacak sayi ({ndays} gun)")
    print(f"  net-pozitif sembol: {pos}/{len(syms)}")


def main() -> int:
    c = client()
    print(f"S&P100 evreni: {len(SP100)} sembol")
    dd = daily(c, SP100, FULL_START, FULL_END)
    print(f"gunluk bar cekildi: {len(dd)} sembol\n")

    full = run_window(c, dd, FULL_START, FULL_END, "tam 2y")
    binw = run_window(c, dd, BIN_START, BIN_END, "binance penceresi")

    # the hypothesis the live bot is testing — dumped so trade_report can show it
    out = os.path.join(CACHE, "..", "gapfade_sp100_trades.jsonl")
    with open(os.path.abspath(out), "w") as f:
        for t in full:
            f.write(json.dumps(t) + "\n")

    print("=" * 92)
    print("IDIO GAP FADE — S&P 100, GERCEK HISSE (Alpaca SIP)")
    print(f"kural: acilis >= +{100*GAP_MIN:.0f}% VE gun icinde <= {GAP_IDIO_MAX} gapper -> short, 15:55 kapat")
    print("brut (komisyon ~0, spread ~1-3bps bu isimlerde)")

    report(f"A) FIDELITE — tam 2y pencere ({FULL_START} → {FULL_END})\n"
           f"   iddia: +73.9bps/trade, t=+2.47, 42/62 sembol pozitif", full)
    report(f"B) POPULASYON — Binance ile AYNI takvim ({BIN_START} → {BIN_END})\n"
           f"   ayni gunlerde Binance evreni: -262bps, t=-3.21", binw)

    if full and binw:
        older = [t for t in full if t["date"] < BIN_START]
        report(f"C) kalan 18 ay ({FULL_START} → {BIN_START})", older)

    if binw:
        print("\nTRADE LISTESI (B — Binance penceresi, S&P100):")
        for t in sorted(binw, key=lambda x: x["date"]):
            print(f"  {t['date']}  {t['sym']:6s} gap {t['gap']:+6.2f}%  gapper={t['n_gappers']}"
                  f"  short {1e4*t['ret']:+8.1f}bps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
