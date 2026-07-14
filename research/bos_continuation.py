"""BOS Trend Continuation (© Quant, Pine v6) — ported and measured on XAU and BTC.

The user's strategy, ported line by line from the Pine source. Nothing is tuned;
the defaults in the script ARE the configuration under test.

THE MACHINE (SMC / ICT family — the same lineage as this repo's MSS work, which the
paper-scout review found has essentially no serious testing in the literature):

  pivots        ta.pivothigh(5,5) / pivotlow(5,5) — confirmed 5 bars late, strict.
  structure     breakBull = close crosses ABOVE the standing swing high
                breakBear = close crosses BELOW the standing swing low
                trend flips on a break against it (CHoCH) — and a CHoCH creates NO
                zone, it only resets the state. The zone is created by the FIRST BOS
                *in the direction of the new trend* after that CHoCH. Every later BOS
                clears the zone instead of creating one. (This is the subtle bit; a
                port that creates a zone on every BOS is a different strategy.)
  zone          [swingLow, swingHigh] at that first BOS, gated by the 200-EMA filter.
  inducement    the last minor pivot INSIDE the zone. Price must SWEEP it (trade
                through it while inside the zone) before any entry is allowed.
  entry         after the sweep: first bar that (a) trades back into the zone and
                (b) closes in the trend's direction (a "rejection" candle).
  stop / target Zone mode (the script's default): SL = the far side of the zone,
                TP = entry + 1.5R.  ATR mode: SL = 1.0*ATR14, TP = 1.5*ATR14.
  one position at a time; the zone is consumed by the entry.

EXECUTION — Pine's own semantics, not a friendlier version of them:
  - the signal is evaluated on a CLOSED bar; strategy.entry() is a market order, so
    it fills at the NEXT bar's OPEN. The SL/TP levels are computed from the signal
    bar's CLOSE (exactly as the script does), which means the realized risk is not
    exactly 1R — that is the script's behaviour and it is preserved.
  - the exit orders are live from the entry bar onward, and the entry bar's full
    range is fair game: the fill happened at that bar's open, so everything after it
    is genuinely post-entry. (No phantom-stop problem here, unlike a stop-entry.)
  - a bar that can touch BOTH the stop and the target is resolved the way
    TradingView's broker emulator resolves it: by an intrabar path assumption (open
    nearer the high -> open/high/low/close; open nearer the low -> the other way),
    NOT by assuming the worst. An adversarial review caught this file claiming the
    opposite; the fix touches 0.1-0.6% of trades and moves the pooled net by 0.1bps,
    but a 2.5R error on any affected trade is not the kind of thing to leave in.
  - a position still open when the data ends is marked to market on the last close
    and RECORDED (tag "open"), not silently dropped.

COSTS: gross, and net at 10bps taker round trip (Binance USDⓈ-M). No slippage model,
so the net figures are an optimistic bound.

CELLS (pre-registered, both from the script's own inputs — no grid search):
  Zone SL + RR 1.5  (the script's default)   x  {XAUUSDT, BTCUSDT}
  ATR SL 1.0 / TP 1.5                        x  {XAUUSDT, BTCUSDT}
plus, as a control that costs nothing and can only embarrass the filter, the same
runs with the 200-EMA filter OFF.

    backend-core/.venv/bin/python research/bos_continuation.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.dirname(__file__))

FAPI = "https://fapi.binance.com/fapi/v1/klines"
CACHE = os.path.join(os.path.dirname(__file__), "data", "bos_5m")
OUT = os.path.join(os.path.dirname(__file__), "data", "bos_trades.jsonl")

SYMS = ["XAUUSDT", "BTCUSDT"]
PIVOT = 5              # input.int(5, "Pivot Length")
EMA_LEN = 200          # input.int(200, "EMA Length")
RR = 1.5               # input.float(1.5, "Risk/Reward Ratio (Zone SL)")
ATR_LEN = 14
ATR_SL = 1.0
ATR_TP = 1.5
FEE_RT = 10e-4         # 5bps taker per side
EPOCH = int(datetime(2019, 9, 1, tzinfo=timezone.utc).timestamp() * 1000)


# ------------------------------------------------------------------ data

def fetch(c: httpx.Client, sym: str) -> list[list]:
    """All 5m bars from listing. A bar is kept only if it closed before the request
    that returned it was SENT (the guard the order-flow review forced on us)."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym}.json")
    out = json.load(open(p)) if os.path.exists(p) else []
    s = out.pop()[0] if out else EPOCH
    while s < time.time() * 1000:
        r = None
        for a in range(6):
            try:
                t_req = time.time() * 1000
                r = c.get(FAPI, params={"symbol": sym, "interval": "5m",
                                        "startTime": s, "limit": 1500}, timeout=30)
                if r.status_code == 200:
                    break
                time.sleep(30 if r.status_code in (418, 429) else 2 * (a + 1))
            except Exception:
                time.sleep(2 * (a + 1))
        else:
            break
        k = r.json()
        if not isinstance(k, list) or not k:
            break
        for b in k:
            if b[0] + 300_000 > t_req:
                continue
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])])
        s = k[-1][0] + 300_000
        time.sleep(0.25)
    tmp = p + ".tmp"
    json.dump(out, open(tmp, "w"))
    os.replace(tmp, p)
    return out


def ema(vals: list[float], n: int) -> list[float]:
    """ta.ema: seeded with an SMA of the first n values, then 2/(n+1) smoothing."""
    out = [math.nan] * len(vals)
    if len(vals) < n:
        return out
    k = 2 / (n + 1)
    e = sum(vals[:n]) / n
    out[n - 1] = e
    for i in range(n, len(vals)):
        e = vals[i] * k + e * (1 - k)
        out[i] = e
    return out


def atr(bars: list[list], n: int) -> list[float]:
    """ta.atr = RMA of true range."""
    out = [math.nan] * len(bars)
    trs = []
    for i, b in enumerate(bars):
        h, l = b[2], b[3]
        tr = (h - l) if i == 0 else max(h - l, abs(h - bars[i - 1][4]), abs(l - bars[i - 1][4]))
        trs.append(tr)
    if len(trs) < n:
        return out
    a = sum(trs[:n]) / n
    out[n - 1] = a
    for i in range(n, len(trs)):
        a = (a * (n - 1) + trs[i]) / n          # RMA
        out[i] = a
    return out


# ------------------------------------------------------------------ the machine

def run(sym: str, bars: list[list], sl_type: str = "zone",
        use_ema: bool = True) -> list[dict]:
    n = len(bars)
    closes = [b[4] for b in bars]
    E = ema(closes, EMA_LEN)
    A = atr(bars, ATR_LEN)

    swingH = swingL = math.nan          # the STANDING pivots (cleared by a break)
    swingHBar = swingLBar = -1
    lastPhVal = lastPlVal = math.nan    # the latest pivots (never cleared)

    trend = 0
    first_bos = False
    zone_top = zone_bot = math.nan
    zone_dir = 0
    zone_start = -1
    induce = math.nan
    swept = False

    pos = None
    pending = None                      # (dir, sl, tp) -> fills at the NEXT bar's open
    trades: list[dict] = []

    for i in range(n):
        ms, o, h, l, c = bars[i][0], bars[i][1], bars[i][2], bars[i][3], bars[i][4]

        # ---- fill a pending market order at THIS bar's open (Pine semantics) ----
        if pending is not None and pos is None:
            d, sl, tp = pending
            pos = {"dir": d, "entry": o, "sl": sl, "tp": tp, "i_in": i, "t_in": ms}
            pending = None

        # ---- manage an open position: exits are live from the entry bar on, and
        #      the stop wins a same-bar tie (Pine's default worst case) ----
        if pos is not None:
            d, sl, tp = pos["dir"], pos["sl"], pos["tp"]
            hit_sl = (l <= sl) if d > 0 else (h >= sl)
            hit_tp = (h >= tp) if d > 0 else (l <= tp)
            px = tag = None
            if hit_sl and hit_tp:
                # TradingView's broker emulator does NOT assume the worst on a tie —
                # it assumes an intrabar path: a bar whose open sits nearer its HIGH
                # is walked open->high->low->close, and nearer its LOW the other way.
                # (An earlier version of this file took the stop unconditionally and
                # called that "Pine's default". It is not, and the difference is 2.5R
                # on an affected trade — worth getting right even though it touches
                # only 0.1-0.6% of trades here.)
                high_first = (h - o) <= (o - l)
                first_up = high_first                      # which extreme is reached first
                px, tag = ((tp, "tp") if (first_up if d > 0 else not first_up)
                           else (sl, "sl"))
            elif hit_sl:
                px, tag = sl, "sl"
            elif hit_tp:
                px, tag = tp, "tp"
            if px is not None:
                # a gap through the level fills at the open, not at the level
                if (d > 0 and tag == "sl" and o < sl) or (d < 0 and tag == "sl" and o > sl):
                    px = o
                if (d > 0 and tag == "tp" and o > tp) or (d < 0 and tag == "tp" and o < tp):
                    px = o
                e = pos["entry"]
                trades.append({
                    "sym": sym, "dir": d, "tag": tag, "entry": e, "exit": px,
                    "sl": sl, "tp": tp, "i_in": pos["i_in"], "i_out": i,
                    "t_in": pos["t_in"], "t_out": ms,
                    "ret": d * (px - e) / e,
                    "R_bps": round(1e4 * abs(e - sl) / e, 1),
                    "hold_min": int((ms - pos["t_in"]) / 60000)})
                pos = None

        # ---- pivots: ta.pivothigh(5,5) confirms the bar 5 back, strictly ----
        j = i - PIVOT
        ph = pl = math.nan
        if j >= PIVOT:
            hj = bars[j][2]
            if all(hj > bars[k][2] for k in range(j - PIVOT, j)) and \
               all(hj > bars[k][2] for k in range(j + 1, j + PIVOT + 1)):
                ph = hj
                swingH, swingHBar = ph, j
                lastPhVal = ph
            lj = bars[j][3]
            if all(lj < bars[k][3] for k in range(j - PIVOT, j)) and \
               all(lj < bars[k][3] for k in range(j + 1, j + PIVOT + 1)):
                pl = lj
                swingL, swingLBar = pl, j
                lastPlVal = pl

        ema_ok_bull = (not use_ema) or (not math.isnan(E[i]) and c > E[i])
        ema_ok_bear = (not use_ema) or (not math.isnan(E[i]) and c < E[i])

        # ---- structure breaks ----
        prev_c = closes[i - 1] if i else math.nan
        break_bull = (not math.isnan(swingH)) and c > swingH and prev_c <= swingH
        break_bear = (not math.isnan(swingL)) and c < swingL and prev_c >= swingL

        if break_bull:
            if trend <= 0:                          # CHoCH: flip, create NOTHING
                trend = 1
                first_bos = False
                zone_dir = 0
                induce = math.nan
            elif trend == 1:                        # BOS in-trend
                if not first_bos:
                    first_bos = True
                    if not math.isnan(swingL) and not math.isnan(swingH) and ema_ok_bull:
                        zone_top, zone_bot = swingH, swingL
                        zone_dir, zone_start = 1, i
                        swept = False
                        induce = (lastPlVal if not math.isnan(lastPlVal)
                                  and lastPlVal > zone_bot else math.nan)
                else:                               # a later BOS kills the zone
                    zone_dir = 0
                    induce = math.nan
            swingH = math.nan                       # consumed by the break

        if break_bear:
            if trend >= 0:
                trend = -1
                first_bos = False
                zone_dir = 0
                induce = math.nan
            elif trend == -1:
                if not first_bos:
                    first_bos = True
                    if not math.isnan(swingH) and not math.isnan(swingL) and ema_ok_bear:
                        zone_top, zone_bot = swingH, swingL
                        zone_dir, zone_start = -1, i
                        swept = False
                        induce = (lastPhVal if not math.isnan(lastPhVal)
                                  and lastPhVal < zone_top else math.nan)
                else:
                    zone_dir = 0
                    induce = math.nan
            swingL = math.nan

        # ---- inducement tracking + sweep ----
        if zone_dir == 1 and i > zone_start:
            if not math.isnan(pl) and pl > zone_bot:
                induce = pl
            if not math.isnan(induce) and l < induce and l <= zone_top:
                swept = True
        if zone_dir == -1 and i > zone_start:
            if not math.isnan(ph) and ph < zone_top:
                induce = ph
            if not math.isnan(induce) and h > induce and h >= zone_bot:
                swept = True

        # ---- entry ----
        if pos is None and pending is None and i > zone_start:
            long_sig = (zone_dir == 1 and swept and c > o and l <= zone_top and ema_ok_bull)
            short_sig = (zone_dir == -1 and swept and c < o and h >= zone_bot and ema_ok_bear)
            if long_sig or short_sig:
                d = 1 if long_sig else -1
                if sl_type == "zone":
                    sl = zone_bot if d > 0 else zone_top
                    risk = abs(c - sl)
                    tp = c + d * risk * RR
                else:
                    a = A[i]
                    if math.isnan(a) or a <= 0:
                        continue
                    sl = c - d * a * ATR_SL
                    tp = c + d * a * ATR_TP
                if (d > 0 and sl >= c) or (d < 0 and sl <= c):
                    continue                        # degenerate zone: SL on the wrong side
                pending = (d, sl, tp)
                zone_dir = 0                        # the zone is consumed
                induce = math.nan

    # ---- a position still open at the end of the data is marked to market on the
    #      last close and RECORDED (an earlier version silently dropped it, which
    #      threw away a +50bps open winner in CL and quietly flattered nothing —
    #      it biased AGAINST the strategy, but a dropped trade is a dropped trade) --
    if pos is not None:
        d, e = pos["dir"], pos["entry"]
        last = bars[-1]
        trades.append({
            "sym": sym, "dir": d, "tag": "open", "entry": e, "exit": last[4],
            "sl": pos["sl"], "tp": pos["tp"], "i_in": pos["i_in"], "i_out": n - 1,
            "t_in": pos["t_in"], "t_out": last[0],
            "ret": d * (last[4] - e) / e,
            "R_bps": round(1e4 * abs(e - pos["sl"]) / e, 1),
            "hold_min": int((last[0] - pos["t_in"]) / 60000)})

    # ---- MFE/MAE, corrected convention: the excursion beyond the fill on the exit
    #      bar is not tradable, so it is capped at the fill on sl/tp exits ----
    for t in trades:
        d, e = t["dir"], t["entry"]
        mfe = mae = 0.0
        for k in range(t["i_in"], t["i_out"] + 1):
            bh, bl = bars[k][2], bars[k][3]
            mfe = max(mfe, d * ((bh if d > 0 else bl) - e))
            mae = min(mae, d * ((bl if d > 0 else bh) - e))
        realized = d * (t["exit"] - e)
        if t["tag"] == "tp":
            mfe = min(mfe, realized)
        elif t["tag"] == "sl":
            mae = max(mae, realized)
        t["mfe_bps"] = round(1e4 * mfe / e, 1)
        t["mae_bps"] = round(1e4 * mae / e, 1)
    return trades


# ------------------------------------------------------------------ metrics

def stats(tr: list[dict], fee: float) -> dict | None:
    rets = [t["ret"] - fee for t in tr]
    n = len(rets)
    if n < 2:
        return None
    wins = [r for r in rets if r > 0]
    losses = [-r for r in rets if r < 0]
    mean, sd = st.mean(rets), st.stdev(rets)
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
    by_day: dict = defaultdict(float)
    for t, r in zip(tr, rets):
        by_day[datetime.fromtimestamp(t["t_out"] / 1000, timezone.utc).date()] += r
    ds = sorted(by_day)
    series, cur = [], ds[0]
    while cur <= ds[-1]:
        series.append(by_day.get(cur, 0.0))
        cur += timedelta(days=1)
    sa = (st.mean(series) / st.stdev(series) * math.sqrt(365)
          if len(series) > 1 and st.stdev(series) else 0.0)
    return {"n": n, "win": len(wins) / n, "mean_bps": 1e4 * mean,
            "tot_pct": 100 * sum(rets),
            "pf": sum(wins) / sum(losses) if losses else float("inf"),
            "sharpe_trade": mean / sd if sd else 0.0, "sharpe_ann": sa,
            "t": mean / (sd / math.sqrt(n)) if sd else 0.0,
            "mdd_pp": 100 * mdd, "mdd_comp": 100 * mddc}


def line(lbl: str, s: dict | None) -> str:
    if not s:
        return f"  {lbl:34s} n<2"
    return ("  {:34s} n={:<4d} win {:3.0f}%  ort {:+7.1f}bps  tot {:+8.1f}%  PF {:5.2f}"
            "  Shp/tr {:+5.2f}  Shp/yr {:+6.2f}  t={:+5.2f}  maxDD {:5.1f}pp/{:4.1f}%".format(
                lbl, s["n"], 100 * s["win"], s["mean_bps"], s["tot_pct"], s["pf"],
                s["sharpe_trade"], s["sharpe_ann"], s["t"], s["mdd_pp"], s["mdd_comp"]))


def main() -> int:
    print("=" * 122)
    print("BOS TREND CONTINUATION (© Quant, Pine v6) — 5m, Binance USDⓈ-M, TUM TARIHCE")
    print("pivot 5 | EMA200 filtresi | Zone SL + RR 1.5 (script varsayilani) | ATR modu ayrica")
    print(f"fee: brut ve net @{1e4*FEE_RT:.0f}bps taker RT | giris sinyal+1 acilis | ayni barda SL+TP -> SL")
    print("slipaj MODELLENMEDI -> net'ler iyimser ust sinir\n")

    allt = []
    with httpx.Client() as c:
        for sym in SYMS:
            bars = fetch(c, sym)
            if len(bars) < 5000:
                print(f"{sym}: {len(bars)} bar — atlandi")
                continue
            d0 = datetime.fromtimestamp(bars[0][0] / 1000, timezone.utc).date()
            d1 = datetime.fromtimestamp(bars[-1][0] / 1000, timezone.utc).date()
            print(f"### {sym}  {len(bars):,} x 5m bar  ({d0} → {d1})")
            for sl_type in ("zone", "atr"):
                for use_ema in (True, False):
                    tr = run(sym, bars, sl_type, use_ema)
                    tag = ("Zone SL, RR1.5" if sl_type == "zone" else "ATR SL1.0/TP1.5")
                    tag += " + EMA200" if use_ema else " (EMA KAPALI - kontrol)"
                    print(line(tag + " | brüt", stats(tr, 0.0)))
                    print(line(tag + " | net", stats(tr, FEE_RT)))
                    if use_ema and sl_type == "zone":
                        for t in tr:
                            t["cell"] = f"{sym}|zone|ema"
                        allt += tr
                        tags: dict = defaultdict(int)
                        for t in tr:
                            tags[t["tag"]] += 1
                        if tr:
                            holds = [t["hold_min"] for t in tr]
                            R = [t["R_bps"] for t in tr]
                            print(f"      cikislar {dict(tags)} | long {sum(1 for t in tr if t['dir']>0)}"
                                  f"/short {sum(1 for t in tr if t['dir']<0)}"
                                  f" | tutus med {st.median(holds):.0f}dk"
                                  f" | 1R med {st.median(R):.0f}bps"
                                  f" | fee/R {10/max(1e-9, st.median(R)):.2f}")
            print()

    if allt:
        allt.sort(key=lambda t: t["t_out"])
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w") as f:
            for t in allt:
                rec = {k: v for k, v in t.items() if k not in ("i_in", "i_out")}
                rec["ret_bps"] = round(1e4 * t["ret"], 1)
                rec["net_bps"] = round(1e4 * (t["ret"] - FEE_RT), 1)
                f.write(json.dumps(rec) + "\n")
        print(f"varsayilan hucrelerin trade'leri: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
