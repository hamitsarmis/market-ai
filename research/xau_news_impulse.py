"""Backtest the LIVE bot: 1-second impulse momentum on gold/silver perps at macro releases.

`/home/kali/pump_detector/xau/news_bot.py` is running with real orders. Its own log shows
zero trades in six days — only `start` and `ws_connect`. So it has never been tested by the
market. This tests it against history.

It is NOT the straddle from `straddle_release.py`, and my earlier result does not apply:

    straddle : arm stops at +-buffer around the PRE-RELEASE price, on 1-minute bars, SPY/QQQ
    this bot : follow the direction of any ONE-SECOND move >= 0.2%, on XAG/XAU perps

Different reference, different resolution, different asset class. Commodities carry real
rate/dollar sensitivity that an index ETF does not, so the move/cost ratio could differ —
and that ratio is precisely what killed the straddle (SPY moves 0.152% against 0.14% cost).

Replicated exactly from the bot's source:
  TRIGGER   0.2%   one-second close-to-close move (move = c1/c0 - 1)
  direction sign of that move
  TP        2.0%   SL 1.0%   HOLD 60s   (whichever comes first)
  window    the single minute at 08:30 ET and at 14:00 ET  (`window_of` matches h AND m)
  one signal per window (`self.signaled.add(key)`)

Second-resolution closes are rebuilt from `aggTrades` — every print, bucketed by second —
which is what the bot's bookTicker stream approximates. Entry is charged the taker fee and
a half-spread; the bot enters at ask (long) or bid (short), so the spread is real, not
assumed.

Release timestamps come from the cached macro scan (CPI / FOMC / NFP).

    python research/xau_news_impulse.py --symbol XAGUSDT
"""

from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from straddle_release import CACHE  # noqa: E402

FAPI = "https://fapi.binance.com/fapi/v1/aggTrades"
TRIGGER, TP, SL, HOLD = 0.002, 0.020, 0.010, 60.0   # overridable via --trigger-pct
FEE_SIDE = 0.0005          # USDⓈ-M taker, per side
WINDOW_SECS = 60           # the bot only watches the single release minute


def agg_trades(client, symbol, t0, secs) -> list[dict]:
    """Every print in [t0, t0+secs). Paginates on fromId when a page fills."""
    out, start = [], int(t0.timestamp() * 1000)
    end = start + secs * 1000
    while start < end:
        for attempt in range(4):
            try:
                r = client.get(FAPI, params={"symbol": symbol, "startTime": start,
                                             "endTime": min(start + 60_000, end), "limit": 1000},
                               timeout=25)
                if r.status_code == 200:
                    break
                time.sleep(1.5 * (attempt + 1))
            except Exception:
                time.sleep(1.5 * (attempt + 1))
        else:
            return out
        page = r.json()
        if not isinstance(page, list) or not page:
            start += 60_000
            continue
        out.extend(page)
        last = page[-1]["T"]
        start = (last + 1) if len(page) == 1000 else start + 60_000
    return out


def second_closes(trades) -> dict[int, float]:
    """Last print of each epoch-second — the bot's `sec_close`."""
    out: dict[int, float] = {}
    for t in trades:
        out[t["T"] // 1000] = float(t["p"])
    return out


def simulate(sc: dict[int, float], t0_sec: int) -> dict | None:
    """The bot's logic, second by second. Returns the realized trade or None."""
    secs = sorted(s for s in sc if t0_sec <= s < t0_sec + WINDOW_SECS)
    entry = direction = entry_sec = None
    for s in secs:
        c1, c0 = sc.get(s), sc.get(s - 1)
        if c1 is None or c0 is None or c0 <= 0:
            continue
        move = c1 / c0 - 1.0
        if abs(move) >= TRIGGER:
            direction = 1 if move > 0 else -1
            entry, entry_sec = c1, s          # bot fills at the book right after
            break
    if entry is None:
        return None

    for s in range(entry_sec + 1, entry_sec + int(HOLD) + 1):
        p = sc.get(s)
        if p is None:
            continue
        r = direction * (p - entry) / entry
        if r <= -SL:
            return {"ret": -SL, "tag": "sl", "dir": direction}
        if r >= TP:
            return {"ret": TP, "tag": "tp", "dir": direction}
    last = next((sc[s] for s in range(entry_sec + int(HOLD), entry_sec, -1) if s in sc), entry)
    return {"ret": direction * (last - entry) / entry, "tag": "hold", "dir": direction}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="XAGUSDT")
    ap.add_argument("--half-spread-bps", type=float, default=2.0,
                    help="the bot enters at ask/bid, so it crosses; charged on both legs")
    ap.add_argument("--trigger-pct", type=float, default=None,
                    help="override the 0.2%% trigger. Derive it from the asset's own 1s "
                         "volatility (same z-score), do NOT sweep it — sweeping is fitting.")
    a = ap.parse_args()
    if a.trigger_pct is not None:
        globals()["TRIGGER"] = a.trigger_pct / 100
    hs = a.half_spread_bps / 10_000.0
    cost = 2 * FEE_SIDE + 2 * hs

    rel = json.load(open(CACHE))
    onboard = {"XAUUSDT": datetime(2025, 12, 11, tzinfo=timezone.utc),
               "XAGUSDT": datetime(2026, 1, 7, tzinfo=timezone.utc)}[a.symbol]
    events = sorted((k, datetime.fromisoformat(v.replace("Z", "+00:00")))
                    for k, v in rel.items())
    usable = [(k, t) for k, t in events if t >= onboard]
    print(f"{a.symbol}: {len(events)} releases in cache, {len(usable)} after the perp listed "
          f"({onboard:%Y-%m-%d})")
    print(f"bot params: trigger {100*TRIGGER}%/1s, TP {100*TP}%, SL {100*SL}%, hold {HOLD:.0f}s")
    print(f"cost: {1e4*cost:.1f}bps round trip (taker {1e4*2*FEE_SIDE:.0f} + spread "
          f"{1e4*2*hs:.0f})\n")
    if len(usable) < 8:
        print("too few releases with perp history")
        return 1

    trades, fired, dry = [], 0, 0
    with httpx.Client() as c:
        for k, t0 in usable:
            # the bot's window is the release MINUTE; align to its start
            t0m = t0.replace(second=0, microsecond=0)
            tr = agg_trades(c, a.symbol, t0m - timedelta(seconds=2), WINDOW_SECS + HOLD + 5)
            if len(tr) < 30:
                continue
            sc = second_closes(tr)
            res = simulate(sc, int(t0m.timestamp()))
            if res is None:
                dry += 1
                continue
            fired += 1
            res.update(key=k, t=t0m)
            trades.append(res)
            print(f"  {k:16s} {t0m:%Y-%m-%d %H:%M}  {'LONG ' if res['dir']>0 else 'SHORT'} "
                  f"{res['tag']:4s} gross {100*res['ret']:+.3f}%")

    print(f"\n{fired} triggered, {dry} never reached the {100*TRIGGER}% one-second move")
    if not trades:
        print("\nThe bot's trigger never fires on these releases. That is why its log is empty.")
        return 0

    nets = [t["ret"] - cost for t in trades]
    n = len(nets)
    w = [x for x in nets if x > 0]
    gl = -sum(x for x in nets if x < 0)
    pf = (sum(w) / gl) if gl > 0 else float("inf")
    print(f"\nn={n}  net {100*sum(nets):+.2f}%  win {100*len(w)/n:.0f}%  PF {pf:.2f}")
    print(f"  gross {100*sum(t['ret'] for t in trades):+.2f}%  cost {100*n*cost:.2f}%")
    if n > 1:
        mean, sd = st.mean(nets), st.stdev(nets)
        t_stat = mean / (sd / (n ** 0.5)) if sd else 0
        print(f"  per trade {1e4*mean:+.1f}bps  std {1e4*sd:.0f}bps  t={t_stat:.2f}"
              f"  {'(significant)' if abs(t_stat) > 2 else '(NOT distinguishable from zero)'}")
    tags = defaultdict(int)
    for t in trades:
        tags[t["tag"]] += 1
    print(f"  exits: {dict(tags)}")

    notional = 4000.0
    print(f"\nat the bot's ${notional:,.0f} notional: {sum(nets)*notional:+,.2f} USD over {n} trades")
    return 0


if __name__ == "__main__":
    sys.exit(main())
