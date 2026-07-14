"""Shadow paper-trader: flip-close on 15m Binance metal perps (XAU, XAG, XPT).

Strategy per symbol: the user's Session Sweep & MSS machine with the flip-close
exit architecture — TP kept (swept session's far side / 2R fallback), NO
stop-loss, NO Asia-open flatten; an opposite-direction MSS signal closes the
position at the next 15m bar's open. One position at a time per symbol.

Engine: imported UNCHANGED from mss_flip_exit.run3 — the code whose baseline
mode reproduced the verified backtest trade-for-trade at 5m and 15m. This file
only fetches bars, replays, and logs; the strategy cannot drift from the
backtest because there is no second copy of it.

Fills: entries and exits at the next 15m bar's open, exactly as the backtest
assumes; these perps are liquid enough that a market order at bar open is ~±1bp
of the printed open. ret_bps is gross; net10 (−10bps taker RT) rides along.

Stateless-by-recompute (same pattern as mss-shadow): every poll incrementally
extends a per-symbol 15m bar cache (window opens WARMUP_DAYS before that
symbol's anchor so session levels and pivots are warm), drops bars not provably
closed before the request was sent, replays run3 over the whole window, and
appends only events the log has not seen (key = "SYM:t_in"). Cache writes are
atomic; cache and log reads tolerate a torn tail (a kill mid-write degrades to
a refetch/re-log, never a wedged loop). Kill/restart at any moment — the JSONL
on the mounted volume is the only state. Run exactly ONE writer: never a host
copy while the container runs.

Anchors are per symbol — each symbol's forward watch starts the day it was
added, pre-anchor trades belong to the backtest era (XAU carries its original
2026-07-11 anchor over from the single-symbol xau-flip-shadow bot).

Backtest context (2025-12/2026-01 listing → 2026-07-11, 15m, flip-close,
net @10bps): XAU −4.4bps/n=26 · XAG +16.6bps PF 4.52/n=13 · XPT +3.2bps/n=18.
XAG is the only net-positive cell ever seen in this project — on 13 trades,
after ~57 looks at the same data. That is precisely a candidate and nothing
more; this bot exists to give it (and its siblings) an untouched forward
sample.

    docker build -f research/Dockerfile.mss -t mss-shadow research/
    docker run -d --name metals-flip-shadow --restart unless-stopped \
        -v /home/kali/market-ai/research/data:/app/data mss-shadow \
        python metals_flip_bot.py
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

MODE = "flip_close"
FAPI = "https://fapi.binance.com/fapi/v1/klines"
BAR_MS = 15 * 60_000
ANCHORS = {  # per-symbol forward-watch start (UTC ms)
    "XAUUSDT": int(datetime(2026, 7, 11, tzinfo=timezone.utc).timestamp() * 1000),
    "XAGUSDT": int(datetime(2026, 7, 12, tzinfo=timezone.utc).timestamp() * 1000),
    "XPTUSDT": int(datetime(2026, 7, 12, tzinfo=timezone.utc).timestamp() * 1000),
}
WARMUP_DAYS = 10                     # session levels + pivots warm before anchor
DATA = os.path.join(os.path.dirname(__file__), "data")
LOG = os.path.join(DATA, "metals_flip_log.jsonl")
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


def fetch_bars(client: httpx.Client, sym: str) -> list[list]:
    """Incremental per-symbol 15m cache; a bar counts as final only if it closed
    before the request that could have returned it was sent."""
    cache = os.path.join(DATA, f"flip15m_{sym}.json")
    out = []
    if os.path.exists(cache):
        try:
            out = json.load(open(cache))
        except ValueError:
            log("cache_corrupt", sym=sym, note="truncated cache dropped; refetching")
    start = ANCHORS[sym] - WARMUP_DAYS * 86_400_000
    s = out.pop()[0] if out else start           # refetch the last cached bar
    asof = 0.0
    while s < time.time() * 1000:
        r = None
        for a in range(5):
            try:
                t_req = time.time() * 1000
                r = client.get(FAPI, params={"symbol": sym, "interval": "15m",
                                             "startTime": s, "limit": 1500}, timeout=30)
                if r.status_code == 200:
                    asof = t_req
                    break
                time.sleep(30 if r.status_code in (418, 429) else 2 * (a + 1))
            except Exception as exc:
                log("fetch_error", sym=sym, err=str(exc)[:120])
                time.sleep(2 * (a + 1))
        else:
            return []
        k = r.json()
        if not isinstance(k, list) or not k:
            break
        for b in k:
            # final only if closed before THIS request was sent; the trailing
            # asof-trim misses a bar that closes between two batches and would
            # keep it as a snapshot — non-tail snapshots never self-repair
            if b[0] + BAR_MS > t_req:
                continue
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])])
        s = k[-1][0] + BAR_MS
        time.sleep(0.25)
    while asof and out and out[-1][0] + BAR_MS > asof:
        out.pop()
    os.makedirs(DATA, exist_ok=True)
    tmp = cache + ".tmp"
    with open(tmp, "w") as f:                    # atomic: a kill mid-dump must not
        json.dump(out, f)                        # leave truncated JSON behind
    os.replace(tmp, cache)
    return out


def mfe_mae(bars: list[list], tr: dict) -> tuple[float, float]:
    """In-trade MFE/MAE in bps of entry — excursions the position could ACTUALLY
    have realized.

    Full bar h/l over the holding window; the exit bar counts for tp exits (the
    fill happened inside it) and is excluded for flip/eod exits (filled at its
    open). Crucially, the exit bar's wick BEYOND the exit level is not tradable
    — the position is already flat there — so the favorable side is capped at the
    fill on a tp exit and the adverse side at the fill on an sl exit. Without the
    cap a 9.2bps TP whose exit bar ran on to 13.5bps reports MFE 13.5: money that
    was never on the table."""
    d, e = tr["dir"], tr["entry"]
    last = tr["i_out"] if tr["tag"] == "tp" else tr["i_out"] - 1
    mfe = mae = 0.0
    for k in range(tr["i_in"], last + 1):
        h, l = bars[k][2], bars[k][3]
        mfe = max(mfe, d * ((h if d > 0 else l) - e))
        mae = min(mae, d * ((l if d > 0 else h) - e))
    realized = d * (tr["exit"] - e)
    if tr["tag"] == "tp":
        mfe = min(mfe, realized)
    elif tr["tag"] == "sl":
        mae = max(mae, realized)
    return round(1e4 * mfe / e, 1), round(1e4 * mae / e, 1)


def cycle(client: httpx.Client) -> None:
    seen = seen_keys()
    for sym, anchor in ANCHORS.items():
        bars = fetch_bars(client, sym)
        if len(bars) < 400:
            log("thin_data", sym=sym, bars=len(bars))
            continue
        trades, pos = run3(sym, bars, MODE)
        for t in trades:
            key = f"{sym}:{t['t_in']}"
            if t["t_in"] >= anchor and ("trade", key) not in seen:
                mfe, mae = mfe_mae(bars, t)
                gross = round(1e4 * t["ret"], 1)
                log("trade", key=key, sym=sym, dir=t["dir"], tag=t["tag"],
                    entry=t["entry"], exit=t["exit"], tp=t["tp"], sl_ref=t["sl"],
                    t_in=t["t_in"], t_out=t["t_out"], hold_min=t["hold_min"],
                    ret_bps=gross, net10_bps=round(gross - FEE_BPS, 1),
                    mfe_bps=mfe, mae_bps=mae)
        if pos and pos["t_in"] >= anchor and ("pos_open", f"{sym}:{pos['t_in']}") not in seen:
            log("pos_open", key=f"{sym}:{pos['t_in']}", sym=sym, dir=pos["dir"],
                entry=pos["entry"], tp=pos["tp"], sl_ref=pos["sl"], t_in=pos["t_in"])


def main() -> int:
    log("boot", mode=MODE, tf="15m", anchors=ANCHORS, warmup_days=WARMUP_DAYS,
        fee_bps=FEE_BPS, poll=POLL_SECS,
        note="fills at next 15m open; gross + net10 logged; engine=mss_flip_exit.run3")
    client = httpx.Client()
    once = os.environ.get("FLIP_ONCE") == "1"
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
