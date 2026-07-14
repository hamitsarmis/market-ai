"""ORB on Binance tokenized equity perps — the honest re-measurement.

WHY THIS EXISTS. The Alpaca ORB paper bot never traded: its free plan delays SIP
data 15 minutes, so at 09:35:23 ET the 09:30–09:35 opening range does not exist
yet (15/15 symbols skipped on its first real day). Alpaca's free real-time
alternative (IEX) prints an opening range 2–75% NARROWER than the consolidated
tape — a silently different strategy. Binance lists 117 tokenized equity perps
with free, real-time, un-delayed data. This measures whether the strategy the bot
was built to run survives ON THE INSTRUMENT WE WOULD ACTUALLY TRADE.

FEASIBILITY (measured before writing this): on single-name perps the US open is
real — the 09:00 ET hour carries 16–24% of daily volume and |5m return| jumps
from ~5-6bps overnight to 25–36bps at the open. The opening range has a substrate.
ETFs (SPY/QQQ/SOXL/...) show a much weaker open and are reported separately.

STRATEGY — ported verbatim from research/orb_paper_bot.py, nothing tuned:
  OR        = 09:30–09:35 ET (five 1m bars)
  direction = OR body: close > open -> long, close < open -> short, doji -> skip
  entry     = stop order at the OR extreme (high for long, low for short); it
              rests until filled or 15:55 ET
  stop      = 1R = STOP_ATR_FRAC (0.10) x ATR(14), placed 1R from the FILL
  target    = none
  exit      = 15:55 ET (flatten before the close auction)
  one position per symbol per day.

COSTS — this is where a crypto port lives or dies, so all three are charged:
  taker fee : 5bps per side, 10bps round trip (Binance USDⓈ-M VIP0). The entry is
              a stop -> market on trigger -> taker; the exit is a market -> taker.
  funding   : a 09:35→15:55 ET hold spans the 12:00 ET (16:00 UTC) funding stamp.
              Equity perps use funding to track a stock that does NOT trade 24/7,
              so it is structurally large — ignoring it would inflate every number.
              Real per-symbol funding history is fetched and charged at each stamp
              inside the hold (long pays a positive rate, short receives it).
  slippage  : not modeled. Reported net numbers are therefore still OPTIMISTIC,
              and the thin names (24h volume < LIQ_MIN) are excluded rather than
              pretending a $300k/day book fills a market order at the print.

EXECUTION CONVENTIONS. The first version of this file got two of these wrong in
opposite directions, each by more than the edge it was measuring; an adversarial
review caught both. They are spelled out because they ARE the result:

  - ORDER LATENCY. The bot cannot have a stop resting at 09:35:00.000. It waits for
    the OR to close, then makes two HTTP calls per symbol for fifteen symbols; the
    order lands tens of seconds later. The first version filled 46-50% of entries on
    the 09:35 bar at exactly the OR level — the best price available, on the one bar
    where the bot provably had no order. Here the order goes live at the 09:36 bar:
    if price is ALREADY through the level by then the entry is a market chase at the
    09:36 open (what a stop-order submitted below the market actually does), and
    otherwise it rests and triggers normally.
  - PROTECTIVE STOP, ENTRY BAR. The bot submits the stop only after a poll notices
    the fill, 20-40s later; it cannot fire on the wick that PRECEDED the entry. The
    first version tested the stop against the entry bar's full low/high and so
    charged full -1R losses on 14-29% of trades — a third of which closed that bar
    in profit. Here the stop is live from the bar AFTER the entry.
  - a stop fill is the level, or the bar's OPEN if the bar gapped through it — now
    applied to the protective stop as well as the entry stop.
  - no entry on the 15:55 bar (it is the flatten bar; an entry there would exit at
    a price that precedes it).
  - US MARKET HOLIDAYS ARE SKIPPED. A 24/7 perp prints a full 09:30-16:00 "session"
    on Presidents Day; there is no opening auction behind it, and the bot gates on
    the broker's market clock. Those days also fed ATR(14) and deflated it.
  - LIQUIDITY IS JUDGED IN-SAMPLE. Selecting symbols on TODAY's 24h volume, then
    trading their illiquid infancy, is selection on the future. Each symbol must
    clear the floor on its OWN median session volume over the tested window.
  - ATR(14) is built from ET-SESSION days (09:30–16:00 bars), not UTC days: a UTC
    day on a 24/7 perp includes the overnight tape and would inflate ATR.
  - the pooled t-stat treats up to 40 same-day, same-beta positions as independent.
    A DAY-CLUSTERED t is reported next to it; that is the one to believe.

    backend-core/.venv/bin/python research/orb_binance.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from mss_full_backtest import metrics, sharpe_annual  # noqa: E402

ET = ZoneInfo("America/New_York")
FAPI = "https://fapi.binance.com"
CACHE = os.path.join(os.path.dirname(__file__), "data", "orb_binance_1m")
OUT = os.path.join(os.path.dirname(__file__), "data", "orb_binance_trades.jsonl")

OR_OPEN, OR_CLOSE = dtime(9, 30), dtime(9, 35)
FLATTEN_AT = dtime(15, 55)
STOP_ATR_FRAC = 0.10
ATR_DAYS = 14
FEE_RT = 10e-4                     # 5bps taker per side
LIQ_MIN = 5_000_000                # 24h quote volume floor ($) — below this the
#                                    book cannot absorb a market order at the print
MIN_SESSIONS = 15                  # a symbol needs this many session-days to count

# ETFs / levered ETPs among the EQUITY-typed perps: the open is much weaker and they
# are not single-name stories. Binance exposes no ETF flag (SPY, SOXL and TSLA all
# report underlyingType=EQUITY / subType=TradFi), so this hand-list is the only
# classifier — which is why the review caught two errors in it: LITE (Lumentum) and
# USAR (USA Rare Earth) are ordinary stocks and were being dropped from the stock
# bucket, while MVLL (a 2x MRVL ETP) was silently pooling INTO it at double vol.
ETFS = {"SPY", "QQQ", "IWM", "SOXL", "TQQQ", "SQQQ", "UVXY", "XLE", "XBI", "URNM",
        "EWZ", "EWY", "EWJ", "EWT", "DRAM", "SNXX", "STXX", "KORU", "SKHY",
        "SPCX", "BSP", "KSTR", "INTW", "FWDI", "BNC", "QNTX", "CBRS", "MVLL"}

# NYSE holidays inside the sample window (the perps trade straight through them).
US_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
}
# Half-days close at 13:00 ET; a 15:55 "flatten" would be three hours after the
# underlying stopped trading. None fall in the current window, but skip them anyway.
US_HALF_DAYS = {"2026-07-02", "2026-11-27", "2026-12-24"}


def get(c: httpx.Client, path: str, **params) -> list:
    for a in range(6):
        try:
            r = c.get(FAPI + path, params=params, timeout=30)
            if r.status_code == 200:
                return r.json(), time.time() * 1000
            time.sleep(30 if r.status_code in (418, 429) else 2 * (a + 1))
        except Exception:
            time.sleep(2 * (a + 1))
    return [], 0.0


def fetch_1m(c: httpx.Client, sym: str, start: int) -> list[list]:
    """All 1m bars from listing. Incremental cache; a bar is kept only if it closed
    before the request that returned it was SENT (same guard as mss_full_backtest)."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym}.json")
    out = json.load(open(p)) if os.path.exists(p) else []
    s = out.pop()[0] if out else start
    while s < time.time() * 1000:
        k, t_req = get(c, "/fapi/v1/klines", symbol=sym, interval="1m",
                       startTime=s, limit=1500)
        if not isinstance(k, list) or not k:
            break
        for b in k:
            if b[0] + 60_000 > t_req:          # not provably closed
                continue
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]),
                            float(b[4]), float(b[7])])   # t,o,h,l,c,quoteVol
        s = k[-1][0] + 60_000
        time.sleep(0.25)
    tmp = p + ".tmp"
    json.dump(out, open(tmp, "w"))
    os.replace(tmp, p)
    return out


def fetch_funding(c: httpx.Client, sym: str, start: int) -> list[tuple[int, float]]:
    """Real funding history: [(fundingTime ms, rate)] from listing to now."""
    out, s = [], start
    while True:
        k, _ = get(c, "/fapi/v1/fundingRate", symbol=sym, startTime=s, limit=1000)
        if not isinstance(k, list) or not k:
            break
        for r in k:
            out.append((int(r["fundingTime"]), float(r["fundingRate"])))
        if len(k) < 1000:
            break
        s = int(k[-1]["fundingTime"]) + 1
        time.sleep(0.2)
    return out


def sessions(bars: list[list]) -> dict:
    """Group 1m bars into ET session days: {date: {"or": [...], "day": [...]}}.
    `day` holds every bar in 09:30–15:55 ET (the tradable window)."""
    out: dict = defaultdict(lambda: {"or": [], "day": [], "sess": []})
    for b in bars:
        dt = datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(ET)
        if dt.weekday() >= 5:
            continue
        t = dt.time()
        d = dt.date()
        if str(d) in US_HOLIDAYS or str(d) in US_HALF_DAYS:
            continue                              # the perp trades; the stock does not
        if OR_OPEN <= t < dtime(16, 0):
            out[d]["sess"].append(b)              # for ATR (session-day OHLC)
        if OR_OPEN <= t < OR_CLOSE:
            out[d]["or"].append(b)
        if OR_CLOSE <= t <= FLATTEN_AT:
            out[d]["day"].append(b)
    return out


def atr_series(sess_days: list[tuple]) -> dict:
    """ATR(14) of ET-session-day OHLC, as-of the PREVIOUS session (no lookahead)."""
    ohlc = []
    for d, bars in sess_days:
        if not bars:
            continue
        ohlc.append((d, bars[0][1], max(b[2] for b in bars),
                     min(b[3] for b in bars), bars[-1][4]))
    out = {}
    trs = []
    for i, (d, o, h, l, c) in enumerate(ohlc):
        if i > 0:
            pc = ohlc[i - 1][4]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        if len(trs) >= ATR_DAYS:
            out[d] = sum(trs[-ATR_DAYS:]) / ATR_DAYS   # ATR as of the day BEFORE d
        # note: out[d] uses TRs up to and including day d-1 only when we shift below
    # shift: the ATR usable on day d must not include day d itself
    keys = [d for d, *_ in ohlc]
    shifted = {}
    prev = None
    for d in keys:
        if prev is not None and prev in out:
            shifted[d] = out[prev]
        prev = d
    return shifted


def run(sym: str, bars: list[list], funding: list[tuple[int, float]]) -> list[dict]:
    """The ported ORB machine. One trade per session day at most."""
    S = sessions(bars)
    days = sorted(S)
    atr = atr_series([(d, S[d]["sess"]) for d in days])
    fund = sorted(funding)
    trades = []

    for d in days:
        orb, day = S[d]["or"], S[d]["day"]
        if len(orb) < 3 or len(day) < 60 or d not in atr:
            continue                                   # holiday / thin / warmup
        a = atr[d]
        if a <= 0:
            continue
        o, c = orb[0][1], orb[-1][4]
        if o == c:
            continue                                   # doji OR
        d_ = 1 if c > o else -1
        level = max(b[2] for b in orb) if d_ > 0 else min(b[3] for b in orb)
        R = STOP_ATR_FRAC * a

        pos = None
        # day[0] is the 09:35 bar — the bot is still computing the OR and firing HTTP
        # calls during it, so the order goes live at day[1] (09:36). No entry on the
        # last bar (15:55): that is the flatten bar.
        for i in range(1, len(day) - 1):
            b = day[i]
            ms, bo, bh, bl, bc = b[0], b[1], b[2], b[3], b[4]
            if pos is None:
                through = (bo > level) if d_ > 0 else (bo < level)
                if i == 1 and through:
                    entry = bo                     # already past it: market chase at 09:36 open
                elif (bh >= level) if d_ > 0 else (bl <= level):
                    entry = bo if through else level   # gapped through -> pay the open
                else:
                    continue
                pos = {"entry": entry, "i": i, "t_in": ms, "sl": entry - d_ * R}
                continue                           # stop is NOT live on the entry bar:
                #                                    the bot submits it 20-40s after the
                #                                    fill, so it cannot fire on the wick
                #                                    that preceded the entry.
            sl = pos["sl"]
            hit_sl = (bl <= sl) if d_ > 0 else (bh >= sl)
            if hit_sl:
                gapped = (bo < sl) if d_ > 0 else (bo > sl)
                px = bo if gapped else sl          # a stop does not fill better than
                #                                    the open of the bar that gapped it
                trades.append(_close(sym, d, d_, pos, px, "sl", ms, R, a, level, fund))
                pos = None
                break
        if pos is not None:                        # flatten at the 15:55 bar's open
            last = day[-1]
            trades.append(_close(sym, d, d_, pos, last[1], "eod", last[0], R, a, level, fund))
    return trades


def _close(sym, d, d_, pos, px, tag, t_out, R, a, level, fund) -> dict:
    e = pos["entry"]
    ret = d_ * (px - e) / e
    # funding: every stamp strictly inside (t_in, t_out]; a long pays a positive rate
    f = sum(r for ts, r in fund if pos["t_in"] < ts <= t_out)
    return {"sym": sym, "date": str(d), "dir": d_, "tag": tag,
            "entry": e, "exit": px, "sl": pos["sl"], "or_level": level,
            "atr": a, "R_bps": round(1e4 * R / e, 1),
            "t_in": pos["t_in"], "t_out": t_out,
            "hold_min": int((t_out - pos["t_in"]) / 60000),
            "ret": ret, "funding": -d_ * f,
            "ret_net": ret - FEE_RT - d_ * f}


def clustered_t(trades: list[dict], key: str = "ret") -> tuple[float, int]:
    """Up to 40 of these positions open within minutes of the same US open and close
    together at 15:55; one beta-driven tape moves them as a block. Averaging each
    DAY into a single observation and testing across days is the honest statistic —
    the pooled t is inflated by roughly sqrt(trades per day)."""
    by_day: dict = defaultdict(list)
    for t in trades:
        by_day[t["date"]].append(t[key])
    obs = [st.mean(v) for v in by_day.values()]
    if len(obs) < 2:
        return 0.0, len(obs)
    m, sd = st.mean(obs), st.stdev(obs)
    return (m / (sd / math.sqrt(len(obs))) if sd else 0.0), len(obs)


def in_sample_volume(bars: list[list]) -> float:
    """Median DAILY quote volume over the tested window — liquidity judged on the
    data being traded, not on a snapshot of today (which selects on the future)."""
    by_day: dict = defaultdict(float)
    for b in bars:
        by_day[b[0] // 86_400_000] += b[5]
    return st.median(by_day.values()) if by_day else 0.0


def line(lbl: str, s: dict | None, extra: str = "") -> str:
    if not s:
        return f"  {lbl:22s} n<2"
    return ("  {:22s} n={:<5d} ort {:+7.1f}bps  tot {:+8.1f}%  PF {:4.2f}  win {:3.0f}%"
            "  t={:+5.2f}  maxDD {:5.1f}pp{}".format(
                lbl, s["n"], s["mean_bps"], s["tot_pct"], s["pf"], 100 * s["win"],
                s["t"], s["mdd_pp"], extra))


def main() -> int:
    c = httpx.Client()
    info = c.get(FAPI + "/fapi/v1/exchangeInfo", timeout=30).json()
    eq = [s for s in info["symbols"]
          if s.get("underlyingType") == "EQUITY" and s["status"] == "TRADING"]
    eq.sort(key=lambda s: s.get("onboardDate", 0))
    print(f"EQUITY perp: {len(eq)} sembol; likidite ORNEKLEM-ICI medyan gunluk "
          f"hacimle eleniyor (>= ${LIQ_MIN:,}), bugunun anlik goruntusuyle degil\n")

    all_tr: list[dict] = []
    per_sym: dict[str, list] = {}
    for s in eq:
        sym = s["symbol"]
        bars = fetch_1m(c, sym, s.get("onboardDate", 0))
        if len(bars) < 5000:
            continue
        vol = in_sample_volume(bars)
        if vol < LIQ_MIN:
            print(f"  {sym}: medyan gunluk hacim ${vol:,.0f} < esik — atlandi",
                  file=sys.stderr)
            continue
        fund = fetch_funding(c, sym, s.get("onboardDate", 0))
        if not fund:                     # silently charging zero funding while the
            raise SystemExit(            # report claims "real funding" is a lie
                f"{sym}: funding tarihcesi bos — sessizce sifir funding yuklemek yerine duruyorum")
        tr = run(sym, bars, fund)
        if len(tr) < MIN_SESSIONS:
            print(f"  {sym}: {len(tr)} trade (<{MIN_SESSIONS}) — atlandi", file=sys.stderr)
            continue
        per_sym[sym] = tr
        all_tr += tr
        print(f"  {sym}: {len(bars):,} bar, {len(tr)} trade, "
              f"medyan hacim ${vol/1e6:.1f}M", file=sys.stderr, flush=True)

    all_tr.sort(key=lambda t: t["t_out"])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        for t in all_tr:
            f.write(json.dumps(t) + "\n")

    stocks = [t for t in all_tr if t["sym"].replace("USDT", "") not in ETFS]
    etfs = [t for t in all_tr if t["sym"].replace("USDT", "") in ETFS]

    print("=" * 100)
    print("ORB — BINANCE TOKENIZE HISSE PERP (orb_paper_bot kurallari, hicbir sey ayarlanmadi)")
    print(f"OR 09:30-09:35 ET | stop 0.10xATR14 (seans gunu) | TP yok | 15:55 ET flat")
    print(f"maliyet: {1e4*FEE_RT:.0f}bps taker RT + GERCEK funding | slipaj MODELLENMEDI (net'ler iyimser)\n")

    for lbl, grp in (("TEK HISSE", stocks), ("ETF", etfs)):
        if not grp:
            continue
        g = metrics(grp, 0.0)
        netted = [{**t, "ret": t["ret_net"]} for t in grp]
        n = metrics(netted, 0.0)
        sa, nd = sharpe_annual(netted, 0.0)
        fpnl = 1e4 * st.mean([t["funding"] for t in grp])   # P&L, not a burden
        ctg, dg = clustered_t(grp, "ret")
        ctn, dn = clustered_t(grp, "ret_net")
        print(f"{lbl} ({len({t['sym'] for t in grp})} sembol):")
        print(line("  brut", g))
        print(line("  net (fee+funding)", n))
        if n:
            print(f"    t GUN-KUMELENMIS: brut {ctg:+.2f} | net {ctn:+.2f}   ({dg} gun)"
                  f"   <- inanilacak t (havuz t'si eszamanli pozisyonlar yuzunden sisik)")
            print(f"    Sharpe(gunluk ann) {sa:+.2f} | maxDD {n['mdd_pp']:.1f}pp /"
                  f" {n['mdd_comp']:.1f}% bilesik")
            print(f"    funding P&L: {fpnl:+.1f}bps/trade (+ = lehimize)")
            tags = defaultdict(int)
            for t in grp:
                tags[t["tag"]] += 1
            print(f"    cikislar: {dict(tags)}  |  long {sum(1 for t in grp if t['dir']>0)}"
                  f" / short {sum(1 for t in grp if t['dir']<0)}")
        print()

    if stocks:
        print("SEMBOL BAZINDA (tek hisse, net):")
        rows = []
        for sym in sorted({t["sym"] for t in stocks}):
            g = [t for t in stocks if t["sym"] == sym]
            m = metrics([{**t, "ret": t["ret_net"]} for t in g], 0.0)
            if m:
                rows.append((m["mean_bps"], sym, m))
        for mb, sym, m in sorted(rows, reverse=True):
            print(line(f"  {sym}", m))
        pos = sum(1 for mb, *_ in rows if mb > 0)
        print(f"\n  net-pozitif sembol: {pos}/{len(rows)}")

        mid = len(stocks) // 2
        print("\nYARILAR (tek hisse, net):")
        print(line("  ilk yari", metrics([{**t, "ret": t["ret_net"]} for t in stocks[:mid]], 0.0)))
        print(line("  ikinci yari", metrics([{**t, "ret": t["ret_net"]} for t in stocks[mid:]], 0.0)))

    print(f"\ntrade dosyasi: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
