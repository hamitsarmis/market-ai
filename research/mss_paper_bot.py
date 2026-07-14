"""Shadow paper-trader: Session Sweep & MSS on US100/US500, live 5m from Yahoo.

No broker holds these indices for us, so this is a shadow logger in the style of the
user's xau-news-shadow bots: it watches live futures prices (NQ=F, ES=F — what US100/
US500 CFDs are priced off), runs the exact strategy state machine in real time, and
records simulated fills to JSONL. No orders exist anywhere.

Crash-proof by design (a bot died silently this week): NO in-memory state matters.
Every poll refetches a 5-day 5m window, recomputes the whole state machine from scratch,
and appends only what the log has not seen (keyed by signal-bar timestamp). A restart —
or a week offline — just backfills.

Execution model matches the Pine port exactly: signal on a CLOSED 5m bar, entry at the
NEXT bar's open, stop at the sweep extreme, TP at the swept session's far side, same-bar
SL+TP counts as SL, everything flattened at the Asia open. Completed trades log ret_bps
plus MFE/MAE (in structural R) so the SL-width question keeps accruing evidence.

    docker build -f research/Dockerfile.mss -t mss-shadow research/
    docker run -d --name mss-shadow --restart unless-stopped \
        -v /home/kali/market-ai/research/data:/app/data mss-shadow
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import datetime, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from session_sweep_mss import MAX_SHIFT_BARS, NY, PIVOT, SESS, in_sess  # noqa: E402

TICKERS = {"US100": "NQ=F", "US500": "ES=F"}
LOG = os.path.join(os.path.dirname(__file__), "data", "mss_paper_log.jsonl")
POLL_SECS = 120
WARMUP_MS = 24 * 3600 * 1000        # ignore signals in the window's first day


def log(event: str, **kw) -> None:
    rec = {"t": datetime.now(timezone.utc).isoformat(), "event": event, **kw}
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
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


def fetch(client: httpx.Client, tick: str) -> list[list]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{tick}"
           f"?interval=5m&range=5d")
    for a in range(4):
        try:
            r = client.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            if r.status_code == 200:
                d = r.json()["chart"]["result"][0]
                ts, q = d["timestamp"], d["indicators"]["quote"][0]
                now_ms = time.time() * 1000
                bars = []
                for i, t in enumerate(ts):
                    o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
                    if None in (o, h, l, c):
                        continue
                    ms = t * 1000
                    if ms + 300_000 > now_ms:
                        continue                    # bar still forming
                    bars.append([ms, float(o), float(h), float(l), float(c)])
                return bars
        except Exception as exc:
            log("fetch_error", sym=tick, err=str(exc)[:120])
        time.sleep(3 * (a + 1))
    return []


def replay(bars: list[list]) -> tuple[list[dict], list[dict]]:
    """Full state-machine recompute. Returns (signals, completed_trades)."""
    n = len(bars)
    hrs = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY).hour
           for b in bars]
    run_hl = {k: [math.nan, math.nan] for k in SESS}
    active = {k: [math.nan, math.nan] for k in SESS}
    was_in = {k: False for k in SESS}
    last_hi = last_lo = math.nan
    swept_hi = swept_lo = False
    ext_hi = ext_lo = math.nan
    ext_hi_i = ext_lo_i = -10**9
    shift_bear = shift_bull = math.nan
    tgt_bear = tgt_bull = math.nan
    sigs, trades = [], []
    pending, pos = None, None

    for i in range(n):
        ms, o, h, l, c = bars[i]
        hr = hrs[i]

        if pending is not None:
            d, sl_ref, tp = pending
            R = abs(o - sl_ref)
            pos = {"key": pending_key, "entry": o, "dir": d, "sl": sl_ref,
                   "tp": tp, "R": R, "mfe": 0.0, "mae": 0.0, "t_in": ms}
            pending = None

        new_flags = {}
        for k, (lo_h, hi_h) in SESS.items():
            inside = in_sess(hr, lo_h, hi_h)
            new = inside and not was_in[k]
            end = (not inside) and was_in[k]
            if new:
                run_hl[k] = [h, l]
                active[k] = [math.nan, math.nan]
            elif inside:
                run_hl[k][0] = max(run_hl[k][0], h)
                run_hl[k][1] = min(run_hl[k][1], l)
            if end:
                active[k] = [run_hl[k][0], run_hl[k][1]]
            was_in[k] = inside
            new_flags[k] = new

        def close_pos(px, tag):
            nonlocal pos
            d, e, R = pos["dir"], pos["entry"], pos["R"]
            mfe, mae = pos["mfe"], pos["mae"]
            # the exit bar's wick beyond the fill is not tradable — flat there.
            # Cap the favorable side at a tp fill, the adverse side at an sl fill.
            if R > 0:
                realized = d * (px - e) / R
                if tag == "tp":
                    mfe = min(mfe, realized)
                elif tag == "sl":
                    mae = max(mae, realized)
            trades.append({"key": pos["key"], "tag": tag,
                           "entry": e, "exit": px,
                           "ret_bps": round(1e4 * d * (px - e) / e, 1),
                           "mfe_R": round(mfe, 2), "mae_R": round(mae, 2),
                           "t_in": pos["t_in"], "t_out": ms})
            pos = None

        if new_flags["asia"] and pos:
            close_pos(o, "eod")
        if new_flags["asia"]:
            swept_hi = swept_lo = False

        if pos:
            d, e, R = pos["dir"], pos["entry"], pos["R"]
            if R > 0:
                pos["mfe"] = max(pos["mfe"], d * ((h if d > 0 else l) - e) / R)
                pos["mae"] = min(pos["mae"], d * ((l if d > 0 else h) - e) / R)
            hit_sl = (l <= pos["sl"]) if d > 0 else (h >= pos["sl"])
            hit_tp = (h >= pos["tp"]) if d > 0 else (l <= pos["tp"])
            if hit_sl:
                close_pos(pos["sl"], "sl")
            elif hit_tp:
                close_pos(pos["tp"], "tp")

        j = i - PIVOT
        if j >= PIVOT:
            ph = bars[j][2]
            if all(ph > bars[k][2] for k in range(j - PIVOT, j)) and \
               all(ph > bars[k][2] for k in range(j + 1, j + PIVOT + 1)):
                last_hi = ph
            plv = bars[j][3]
            if all(plv < bars[k][3] for k in range(j - PIVOT, j)) and \
               all(plv < bars[k][3] for k in range(j + 1, j + PIVOT + 1)):
                last_lo = plv

        if not any(in_sess(hr, *SESS[k]) for k in SESS):
            sw = False
            for k in ("asia", "london", "ny"):
                if not math.isnan(active[k][0]) and h > active[k][0]:
                    sw, tgt_bear = True, run_hl[k][1]
                    active[k][0] = math.nan
            if sw:
                if not swept_hi:
                    swept_hi, swept_lo = True, False
                    ext_hi, ext_hi_i, shift_bear = h, i, last_lo
                elif h > ext_hi:
                    ext_hi, ext_hi_i, shift_bear = h, i, last_lo
            sw = False
            for k in ("asia", "london", "ny"):
                if not math.isnan(active[k][1]) and l < active[k][1]:
                    sw, tgt_bull = True, run_hl[k][0]
                    active[k][1] = math.nan
            if sw:
                if not swept_lo:
                    swept_lo, swept_hi = True, False
                    ext_lo, ext_lo_i, shift_bull = l, i, last_hi
                elif l < ext_lo:
                    ext_lo, ext_lo_i, shift_bull = l, i, last_hi
            if swept_hi and i - ext_hi_i > MAX_SHIFT_BARS:
                swept_hi = False
            if swept_lo and i - ext_lo_i > MAX_SHIFT_BARS:
                swept_lo = False

            if swept_hi and not math.isnan(shift_bear) and c < shift_bear and i > ext_hi_i:
                swept_hi = False
                if pos is None and pending is None:
                    tp = tgt_bear if not math.isnan(tgt_bear) else c - (ext_hi - c) * 2
                    tp = min(tp, c * 0.9999)
                    pending, pending_key = (-1, ext_hi, tp), ms
                    sigs.append({"key": ms, "dir": "short", "close": c,
                                 "sl": ext_hi, "tp": tp})
            if swept_lo and not math.isnan(shift_bull) and c > shift_bull and i > ext_lo_i:
                swept_lo = False
                if pos is None and pending is None:
                    tp = tgt_bull if not math.isnan(tgt_bull) else c + (c - ext_lo) * 2
                    tp = max(tp, c * 1.0001)
                    pending, pending_key = (1, ext_lo, tp), ms
                    sigs.append({"key": ms, "dir": "long", "close": c,
                                 "sl": ext_lo, "tp": tp})
    return sigs, trades


def main() -> int:
    log("boot", tickers=TICKERS, poll=POLL_SECS)
    client = httpx.Client()
    while True:
        seen = seen_keys()
        for name, tick in TICKERS.items():
            bars = fetch(client, tick)
            if len(bars) < 300:
                log("thin_data", sym=name, bars=len(bars))
                continue
            cutoff = bars[0][0] + WARMUP_MS
            sigs, trades = replay(bars)
            for s in sigs:
                if s["key"] >= cutoff and ("signal", s["key"]) not in seen:
                    log("signal", sym=name, **s)
            for t in trades:
                if t["key"] >= cutoff and ("trade", t["key"]) not in seen:
                    log("trade", sym=name, **t)
        time.sleep(POLL_SECS)


if __name__ == "__main__":
    sys.exit(main())
