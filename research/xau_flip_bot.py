"""Shadow paper-trader: flip-close on 15m XAUUSDT (Binance USDⓈ-M perp).

Strategy: the user's Session Sweep & MSS machine with the flip-close exit
architecture — TP kept (swept session's far side / 2R fallback), NO stop-loss,
NO Asia-open flatten; an opposite-direction MSS signal closes the position at
the next 15m bar's open. One position at a time.

Engine: imported UNCHANGED from mss_flip_exit.run3 — the code whose baseline
mode reproduced the verified backtest trade-for-trade at 5m and 15m. This file
only fetches bars, replays, and logs; the strategy cannot drift from the
backtest because there is no second copy of it.

Fills: entries and exits at the next 15m bar's open, exactly as the backtest
assumes. XAUUSDT perp is liquid; a market order at bar open is ~±1bp of the
printed open, which is why this can stay a shadow instead of a broker account
(Alpaca carries no gold, and GLD only trades 09:30-16:00 ET — useless for a
session-sweep strategy). ret_bps is gross; net10 (−10bps taker RT) rides along.

Stateless-by-recompute (same pattern as mss-shadow): every poll incrementally
extends a local 15m bar cache (window starts WARMUP_DAYS before ANCHOR so
session levels and pivots are warm), drops bars not provably closed before the
request was sent, replays run3 over the whole window, and appends only events
the log has not seen (trade key = t_in, pos_open key = t_in). Kill/restart at
any moment — the JSONL on the mounted volume is the only state. Cache writes
are atomic and both cache and log reads tolerate a torn tail (review findings:
a kill mid-write must degrade to a refetch/re-log, never wedge the loop).

Operational notes: run exactly ONE writer — never a host copy while the
container runs (shared volume, no locking). Scope is trades with
t_in >= ANCHOR by design: a position opened pre-anchor that closes post-anchor
belongs to the backtest era, not this watch (none was open at anchor).

Why this bot exists: the 15m XAU backtest cell (2025-12-11→2026-07-11) read
gross +5.6bps / net −4.4bps on n=26 after ~55 looks at the same data. This is a
forward watch on that gap, not a deployment of a believed edge.

    docker build -f research/Dockerfile.mss -t mss-shadow research/
    docker run -d --name xau-flip-shadow --restart unless-stopped \
        -v /home/kali/market-ai/research/data:/app/data mss-shadow \
        python xau_flip_bot.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from mss_flip_exit import run3  # noqa: E402

SYM = "XAUUSDT"
MODE = "flip_close"
FAPI = "https://fapi.binance.com/fapi/v1/klines"
BAR_MS = 15 * 60_000
ANCHOR = int(datetime(2026, 7, 11, tzinfo=timezone.utc).timestamp() * 1000)
WARMUP_DAYS = 10                     # session levels + pivots warm before ANCHOR
START = ANCHOR - WARMUP_DAYS * 86_400_000
DATA = os.path.join(os.path.dirname(__file__), "data")
CACHE = os.path.join(DATA, "xau_flip_15m.json")
LOG = os.path.join(DATA, "xau_flip_log.jsonl")
POLL_SECS = 120
FEE_BPS = 10.0


def log(event: str, **kw) -> None:
    rec = {"t": datetime.now(timezone.utc).isoformat(), "event": event, **kw}
    os.makedirs(DATA, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(rec, flush=True)


def seen_keys() -> set:
    out = set()
    try:
        with open(LOG) as f:
            for ln in f:
                # A kill mid-append can leave one torn line; skipping it means the
                # event gets re-logged complete next cycle (dedup downstream by key)
                # instead of wedging every future cycle on a JSONDecodeError.
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if "key" in r:
                    out.add((r["event"], r["key"]))
    except FileNotFoundError:
        pass
    return out


def fetch_bars(client: httpx.Client) -> list[list]:
    """Incremental 15m cache from START; a bar counts as final only if it closed
    before the request that could have returned it was sent."""
    out = []
    if os.path.exists(CACHE):
        try:
            out = json.load(open(CACHE))
        except ValueError:
            log("cache_corrupt", note="truncated cache dropped; refetching from START")
    s = out.pop()[0] if out else START           # refetch the last cached bar
    asof = 0.0
    while s < time.time() * 1000:
        r = None
        for a in range(5):
            try:
                t_req = time.time() * 1000
                r = client.get(FAPI, params={"symbol": SYM, "interval": "15m",
                                             "startTime": s, "limit": 1500}, timeout=30)
                if r.status_code == 200:
                    asof = t_req
                    break
                time.sleep(30 if r.status_code in (418, 429) else 2 * (a + 1))
            except Exception as exc:
                log("fetch_error", err=str(exc)[:120])
                time.sleep(2 * (a + 1))
        else:
            return []
        k = r.json()
        if not isinstance(k, list) or not k:
            break
        for b in k:
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])])
        s = k[-1][0] + BAR_MS
        time.sleep(0.25)
    while asof and out and out[-1][0] + BAR_MS > asof:
        out.pop()
    os.makedirs(DATA, exist_ok=True)
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f:                    # atomic: a kill mid-dump must not
        json.dump(out, f)                        # leave truncated JSON behind
    os.replace(tmp, CACHE)
    return out


def mfe_mae(bars: list[list], tr: dict) -> tuple[float, float]:
    """In-trade MFE/MAE in bps of entry (bot convention: full bar h/l; the exit
    bar counts for tp exits, is excluded for flip/eod exits filled at its open)."""
    d, e = tr["dir"], tr["entry"]
    last = tr["i_out"] if tr["tag"] == "tp" else tr["i_out"] - 1
    mfe = mae = 0.0
    for k in range(tr["i_in"], last + 1):
        h, l = bars[k][2], bars[k][3]
        mfe = max(mfe, d * ((h if d > 0 else l) - e))
        mae = min(mae, d * ((l if d > 0 else h) - e))
    return round(1e4 * mfe / e, 1), round(1e4 * mae / e, 1)


def cycle(client: httpx.Client) -> None:
    bars = fetch_bars(client)
    if len(bars) < 400:
        log("thin_data", bars=len(bars))
        return
    trades, pos = run3(SYM, bars, MODE)
    seen = seen_keys()
    for t in trades:
        if t["t_in"] >= ANCHOR and ("trade", t["t_in"]) not in seen:
            mfe, mae = mfe_mae(bars, t)
            gross = round(1e4 * t["ret"], 1)
            log("trade", key=t["t_in"], dir=t["dir"], tag=t["tag"],
                entry=t["entry"], exit=t["exit"], tp=t["tp"], sl_ref=t["sl"],
                t_in=t["t_in"], t_out=t["t_out"], hold_min=t["hold_min"],
                ret_bps=gross, net10_bps=round(gross - FEE_BPS, 1),
                mfe_bps=mfe, mae_bps=mae)
    if pos and pos["t_in"] >= ANCHOR and ("pos_open", pos["t_in"]) not in seen:
        log("pos_open", key=pos["t_in"], dir=pos["dir"], entry=pos["entry"],
            tp=pos["tp"], sl_ref=pos["sl"], t_in=pos["t_in"])


def main() -> int:
    log("boot", sym=SYM, mode=MODE, tf="15m", anchor=ANCHOR, warmup_days=WARMUP_DAYS,
        fee_bps=FEE_BPS, poll=POLL_SECS,
        note="fills at next 15m open; gross + net10 logged; engine=mss_flip_exit.run3")
    client = httpx.Client()
    once = os.environ.get("XAU_FLIP_ONCE") == "1"
    while True:
        try:
            cycle(client)
        except Exception as exc:
            log("cycle_error", err=str(exc)[:200])
        if once:
            return 0
        time.sleep(POLL_SECS)


if __name__ == "__main__":
    sys.exit(main())
