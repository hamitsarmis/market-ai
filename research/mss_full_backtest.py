"""Session Sweep & MSS — FULL-history backtest on Binance commodity perps.

The 7-month port answered "does it work lately"; this answers "how much 5m data
does Binance actually have per symbol, and what does the strategy look like over
ALL of it" — with the full metric set (PF, max drawdown, Sharpe, t) and per-trade
MFE/MAE.

Data: every 5m bar Binance USDⓈ-M serves per symbol, fetched from listing (its
own cache in data/crypto_5m_full/ — the 7-month data/crypto_5m/ cache is NOT
touched or reused). Incremental on rerun (last cached bar refetched), the
still-forming bar dropped.

Strategy: the state machine is a line-for-line copy of session_sweep_mss.run()
(kept in sync BY HAND — if you change one, change the other), extended only to
RECORD each trade (timestamps, prices, structural R) instead of just returns.
Same execution semantics: signal on a closed bar, fill at the next bar's open,
SL wins a same-bar SL+TP tie, one position at a time, Asia open flattens.

Per trade, MFE/MAE two ways (units: structural R = |entry − sweep extreme|, and
bps of entry):
  in-trade : entry → actual exit. Bot convention (mss_paper_bot.replay): the full
             h/l of every bar counts, exit bar included for sl/tp exits; for eod
             exits the flatten bar is excluded (flat from its open).
  no-exit  : entry → the bar before the next Asia open, ignoring SL/TP — the
             path the trade WOULD have walked; feeds TP/SL-width questions.

Metrics (gross AND net @ FEE_RT taker round trip): n, mean bps, total %, PF, win
rate, t-stat, per-trade Sharpe (repo convention: mean÷std, not annualized),
annualized daily Sharpe (UTC exit-date buckets, all-days calendar, √365 — the
perps trade 24/7), max
drawdown of the pooled equity curve sorted by exit time at 1 unit per trade
(additive percentage points + compounded variant), longest drawdown in days,
exit/direction/quarter breakdowns, first/second half.

Outputs: report to stdout; every trade to data/mss_full_trades.jsonl and .csv.

    python research/mss_full_backtest.py
"""

from __future__ import annotations

import csv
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
from session_sweep_mss import (  # noqa: E402
    FEE_RT, MAX_SHIFT_BARS, NY, PIVOT, SESS, SYMS, in_sess)

FAPI = "https://fapi.binance.com/fapi/v1/klines"
CACHE = os.path.join(os.path.dirname(__file__), "data", "crypto_5m_full")
OUT_JSONL = os.path.join(os.path.dirname(__file__), "data", "mss_full_trades.jsonl")
OUT_CSV = os.path.join(os.path.dirname(__file__), "data", "mss_full_trades.csv")
EPOCH = int(datetime(2019, 9, 1, tzinfo=timezone.utc).timestamp() * 1000)


def fetch_all(client: httpx.Client, sym: str) -> list[list]:
    """All 5m bars from listing to now. Incremental cache; forming bar dropped."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{sym}.json")
    out = json.load(open(path)) if os.path.exists(path) else []
    s = out.pop()[0] if out else EPOCH          # refetch last cached bar (was newest)
    asof = 0.0                                  # wall-clock when the last kept batch was REQUESTED
    while s < time.time() * 1000:
        r = None
        for a in range(6):
            try:
                t_req = time.time() * 1000
                r = client.get(FAPI, params={"symbol": sym, "interval": "5m",
                                             "startTime": s, "limit": 1500}, timeout=30)
                if r.status_code == 200:
                    asof = t_req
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
            # final only if closed before THIS request was sent; the trailing
            # asof-trim below misses a bar that closes between two batches
            # (the next batch no longer returns it, so it would survive as a
            # snapshot and — being non-tail — never get repaired incrementally)
            if b[0] + 300_000 > t_req:
                continue
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])])
        s = k[-1][0] + 300_000
        time.sleep(0.3)                         # fapi weight budget (klines@1500 = 10)
    # A bar only counts as final if it CLOSED before we sent the request that could
    # have returned it — checking against "now" leaves a race where a bar closing
    # between response and check survives with snapshot h/l/c.
    while asof and out and out[-1][0] + 300_000 > asof:
        out.pop()
    json.dump(out, open(path, "w"))
    return out


def run_full(sym: str, bars: list[list]) -> list[dict]:
    """session_sweep_mss.run() verbatim + trade recording + MFE/MAE post-pass."""
    n = len(bars)
    hrs = [datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(NY).hour
           for b in bars]
    asia_new = [False] * n

    run_hl = {k: [math.nan, math.nan] for k in SESS}
    active = {k: [math.nan, math.nan] for k in SESS}
    was_in = {k: False for k in SESS}
    last_sw_hi = last_sw_lo = math.nan
    swept_hi = swept_lo = False
    ext_hi = ext_lo = math.nan
    ext_hi_i = ext_lo_i = -10**9
    shift_bear = shift_bull = math.nan
    tgt_bear = tgt_bull = math.nan
    pos = None
    pending = None
    trades: list[dict] = []

    for i in range(n):
        ms, o, h, l, c = bars[i][0], bars[i][1], bars[i][2], bars[i][3], bars[i][4]
        hr = hrs[i]

        # --- fill pending entry at this bar's open ---
        if pending is not None:
            d, sl, tp = pending
            pos = {"dir": d, "entry": o, "sl": sl, "tp": tp, "i_in": i, "t_in": ms}
            pending = None

        # --- session bookkeeping (bar open time) ---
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
        asia_new[i] = new_flags["asia"]

        def close(px: float, tag: str) -> None:
            nonlocal pos
            d = pos["dir"]
            trades.append({"sym": sym, "dir": d, "entry": pos["entry"], "exit": px,
                           "sl": pos["sl"], "tp": pos["tp"], "tag": tag,
                           "ret": d * (px - pos["entry"]) / pos["entry"],
                           "i_in": pos["i_in"], "i_out": i,
                           "t_in": pos["t_in"], "t_out": ms})
            pos = None

        # --- EOD: Asia open closes everything ---
        if new_flags["asia"]:
            if pos:
                close(o, "eod")
            swept_hi = swept_lo = False

        # --- manage open position (SL first on a same-bar tie) ---
        if pos:
            d, sl, tp = pos["dir"], pos["sl"], pos["tp"]
            hit_sl = (l <= sl) if d > 0 else (h >= sl)
            hit_tp = (h >= tp) if d > 0 else (l <= tp)
            if hit_sl:
                close(sl, "sl")
            elif hit_tp:
                close(tp, "tp")

        # --- pivots (confirmed PIVOT bars late; strictly greater/less) ---
        j = i - PIVOT
        if j >= PIVOT:
            ph = bars[j][2]
            if all(ph > bars[k][2] for k in range(j - PIVOT, j)) and \
               all(ph > bars[k][2] for k in range(j + 1, j + PIVOT + 1)):
                last_sw_hi = ph
            plv = bars[j][3]
            if all(plv < bars[k][3] for k in range(j - PIVOT, j)) and \
               all(plv < bars[k][3] for k in range(j + 1, j + PIVOT + 1)):
                last_sw_lo = plv

        # --- sweep + MSS, only outside every session ---
        if not any(in_sess(hr, *SESS[k]) for k in SESS):
            sweeping_hi = False
            for k in ("asia", "london", "ny"):
                lvl = active[k][0]
                if not math.isnan(lvl) and h > lvl:
                    sweeping_hi = True
                    tgt_bear = run_hl[k][1]
                    active[k][0] = math.nan
            if sweeping_hi:
                if not swept_hi:
                    swept_hi, swept_lo = True, False
                    ext_hi, ext_hi_i, shift_bear = h, i, last_sw_lo
                elif h > ext_hi:
                    ext_hi, ext_hi_i, shift_bear = h, i, last_sw_lo

            sweeping_lo = False
            for k in ("asia", "london", "ny"):
                lvl = active[k][1]
                if not math.isnan(lvl) and l < lvl:
                    sweeping_lo = True
                    tgt_bull = run_hl[k][0]
                    active[k][1] = math.nan
            if sweeping_lo:
                if not swept_lo:
                    swept_lo, swept_hi = True, False
                    ext_lo, ext_lo_i, shift_bull = l, i, last_sw_hi
                elif l < ext_lo:
                    ext_lo, ext_lo_i, shift_bull = l, i, last_sw_hi

            if swept_hi and i - ext_hi_i > MAX_SHIFT_BARS:
                swept_hi = False
            if swept_lo and i - ext_lo_i > MAX_SHIFT_BARS:
                swept_lo = False

            if swept_hi and not math.isnan(shift_bear) and c < shift_bear and i > ext_hi_i:
                swept_hi = False
                if pos is None and pending is None:
                    sl = ext_hi
                    tp = tgt_bear if not math.isnan(tgt_bear) else c - (sl - c) * 2
                    tp = min(tp, c * 0.9999)
                    pending = (-1, sl, tp)
            if swept_lo and not math.isnan(shift_bull) and c > shift_bull and i > ext_lo_i:
                swept_lo = False
                if pos is None and pending is None:
                    sl = ext_lo
                    tp = tgt_bull if not math.isnan(tgt_bull) else c + (c - sl) * 2
                    tp = max(tp, c * 1.0001)
                    pending = (1, sl, tp)

    # ---- MFE/MAE post-pass (open position at data end is simply never recorded) ----
    for tr in trades:
        i0, i1, d, e = tr["i_in"], tr["i_out"], tr["dir"], tr["entry"]
        R = abs(e - tr["sl"])
        tr["R_bps"] = round(1e4 * R / e, 1)
        # in-trade window: eod exit bar excluded (flat from its open)
        last = i1 if tr["tag"] in ("sl", "tp") else i1 - 1
        mfe = mae = 0.0
        for k in range(i0, last + 1):
            bh, bl = bars[k][2], bars[k][3]
            mfe = max(mfe, d * ((bh if d > 0 else bl) - e))
            mae = min(mae, d * ((bl if d > 0 else bh) - e))
        # the exit bar's wick beyond the fill is NOT tradable — the position is
        # already flat there. Cap the favorable side at a tp fill and the adverse
        # side at an sl fill, else a 9.2bps TP whose exit bar ran on to 13.5bps
        # reports MFE 13.5: an excursion the trade could never have taken.
        realized = d * (tr["exit"] - e)
        if tr["tag"] == "tp":
            mfe = min(mfe, realized)
        elif tr["tag"] == "sl":
            mae = max(mae, realized)
        tr["mfe_bps"] = round(1e4 * mfe / e, 1)
        tr["mae_bps"] = round(1e4 * mae / e, 1)
        tr["mfe_R"] = round(mfe / R, 2) if R > 0 else None
        tr["mae_R"] = round(mae / R, 2) if R > 0 else None
        # no-exit window: entry bar → bar before the NEXT Asia open after entry
        j = i0 + 1
        while j < n and not asia_new[j]:
            j += 1
        stop = min(j - 1, n - 1)
        mfe = mae = 0.0
        for k in range(i0, stop + 1):
            bh, bl = bars[k][2], bars[k][3]
            mfe = max(mfe, d * ((bh if d > 0 else bl) - e))
            mae = min(mae, d * ((bl if d > 0 else bh) - e))
        tr["mfe_nostop_R"] = round(mfe / R, 2) if R > 0 else None
        tr["mae_nostop_R"] = round(mae / R, 2) if R > 0 else None
        tr["nostop_truncated"] = j >= n
        tr["realized_R"] = round(d * (tr["exit"] - e) / R, 2) if R > 0 else None
        tr["hold_min"] = int((tr["t_out"] - tr["t_in"]) / 60000)
    return trades


# ---------------------------------------------------------------- metrics

def metrics(trades: list[dict], fee: float) -> dict | None:
    """Trades MUST be sorted by t_out. Equity: 1 unit per trade, additive."""
    rets = [t["ret"] - fee for t in trades]
    m = len(rets)
    if m < 2:
        return None
    wins = [x for x in rets if x > 0]
    losses = [-x for x in rets if x < 0]
    mean, sd = st.mean(rets), st.stdev(rets)
    eq = peak = mdd = 0.0
    eqc = peakc = 1.0
    mddc = 0.0
    dd_days = 0.0
    peak_t = trades[0]["t_out"]
    for t, x in zip(trades, rets):
        eq += x
        eqc *= (1 + x)
        if eq >= peak:
            peak, peak_t = eq, t["t_out"]
        else:
            mdd = max(mdd, peak - eq)
            dd_days = max(dd_days, (t["t_out"] - peak_t) / 86400000)
        peakc = max(peakc, eqc)
        mddc = max(mddc, 1 - eqc / peakc)
    return {"n": m, "mean_bps": 1e4 * mean, "tot_pct": 100 * sum(rets),
            "pf": sum(wins) / sum(losses) if losses else float("inf"),
            "win": len(wins) / m,
            "t": mean / (sd / math.sqrt(m)) if sd else 0.0,
            "sharpe_trade": mean / sd if sd else 0.0,
            "mdd_pp": 100 * mdd, "mdd_comp": 100 * mddc, "dd_days": dd_days}


def sharpe_annual(trades: list[dict], fee: float) -> tuple[float | None, int]:
    """Daily net P&L (UTC exit date), ALL calendar days zero-filled, √365.

    These perps trade 24/7 (Sunday is the heaviest exit day — the Friday 20:00 NY
    Asia flatten lands on the UTC weekend), so a weekday/√252 calendar undercounts
    real trading days and inflates nothing consistently."""
    by_day: dict = defaultdict(float)
    for t in trades:
        d = datetime.fromtimestamp(t["t_out"] / 1000, timezone.utc).date()
        by_day[d] += t["ret"] - fee
    if not by_day:
        return None, 0
    d0, d1 = min(by_day), max(by_day)
    days, d = [], d0
    while d <= d1:
        days.append(by_day.get(d, 0.0))
        d += timedelta(days=1)
    if len(days) < 2:
        return None, len(days)
    mu, sd = st.mean(days), st.stdev(days)
    return (mu / sd * math.sqrt(365) if sd else 0.0), len(days)


def q(v: list, p: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, int(p * len(s)))]


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M")


def line(lbl: str, s: dict | None) -> str:
    if not s:
        return f"  {lbl:24s} n<2"
    return ("  {:24s} n={:<5d} ort {:+7.1f}bps  tot {:+8.1f}%  PF {:4.2f}  win {:3.0f}%"
            "  t={:+5.2f}  maxDD {:5.1f}pp".format(
                lbl, s["n"], s["mean_bps"], s["tot_pct"], s["pf"],
                100 * s["win"], s["t"], s["mdd_pp"]))


def main() -> int:
    pooled: list[dict] = []
    cover: list[tuple] = []
    with httpx.Client() as c:
        for sym in SYMS:
            bars = fetch_all(c, sym)
            if len(bars) < 3000:
                print(f"{sym}: {len(bars)} bar, atlandı", file=sys.stderr)
                continue
            tr = run_full(sym, bars)
            gap = sum(1 for a, b in zip(bars, bars[1:]) if b[0] - a[0] > 300_000)
            cover.append((sym, len(bars), bars[0][0], bars[-1][0], gap, len(tr)))
            pooled += tr
            print(f"{sym}: {len(bars):,} bar ({iso(bars[0][0])[:10]} → "
                  f"{iso(bars[-1][0])[:10]}) → {len(tr)} trade", file=sys.stderr)

    pooled.sort(key=lambda t: t["t_out"])

    # ---- dump per-trade files ----
    os.makedirs(os.path.dirname(OUT_JSONL), exist_ok=True)
    cols = ["sym", "t_in", "t_out", "hold_min", "dir", "tag", "entry", "exit",
            "sl", "tp", "ret_bps_gross", "ret_bps_net", "R_bps", "realized_R",
            "mfe_R", "mae_R", "mfe_nostop_R", "mae_nostop_R", "mfe_bps", "mae_bps"]
    with open(OUT_JSONL, "w") as fj, open(OUT_CSV, "w", newline="") as fc:
        w = csv.writer(fc)
        w.writerow(cols)
        for t in pooled:
            rec = {**t, "t_in": iso(t["t_in"]), "t_out": iso(t["t_out"]),
                   "ret_bps_gross": round(1e4 * t["ret"], 1),
                   "ret_bps_net": round(1e4 * (t["ret"] - FEE_RT), 1)}
            fj.write(json.dumps({k: rec[k] for k in rec if k not in ("i_in", "i_out")}) + "\n")
            w.writerow([rec.get(k) for k in cols])

    print("=" * 96)
    print("SESSION SWEEP & MSS — TAM TARİHÇE (Binance USDⓈ-M 5m, listing → bugün)")
    print(f"fee: brüt ve net @{1e4*FEE_RT:.0f}bps taker RT; giriş sinyal+1 açılış; "
          "aynı barda SL+TP → SL; Asia açılışı flatten\n")

    print("KAPSAM:")
    for sym, nb, t0, t1, gap, ntr in cover:
        print(f"  {sym:12s} {nb:>8,} bar   {iso(t0)[:10]} → {iso(t1)[:10]}   "
              f"gap>{300}s: {gap:>5}   trade: {ntr}")

    print("\nPER SYMBOL (net @10bps):")
    for sym, *_ in cover:
        ts = [t for t in pooled if t["sym"] == sym]
        print(line(sym, metrics(ts, FEE_RT)))

    g, nt = metrics(pooled, 0.0), metrics(pooled, FEE_RT)
    sa, ndays = sharpe_annual(pooled, FEE_RT)
    print("\nHAVUZ:")
    print(line("brüt", g))
    print(line(f"net @{1e4*FEE_RT:.0f}bps", nt))
    if nt:
        print(f"\n  Sharpe (trade başına, ann. değil): {nt['sharpe_trade']:+.3f}"
              f"   |  Sharpe (günlük, √365): {sa:+.2f}  ({ndays} gün)")
        print(f"  Max drawdown: {nt['mdd_pp']:.1f}pp (aditif, 1 birim/trade)"
              f"  |  {nt['mdd_comp']:.1f}% (bileşik)  |  en uzun DD {nt['dd_days']:.0f} gün")

    tags = defaultdict(int)
    for t in pooled:
        tags[t["tag"]] += 1
    longs = [t for t in pooled if t["dir"] > 0]
    shorts = [t for t in pooled if t["dir"] < 0]
    print(f"\n  çıkışlar: {dict(tags)}")
    print(line("long (net)", metrics(longs, FEE_RT)))
    print(line("short (net)", metrics(shorts, FEE_RT)))
    holds = [t["hold_min"] for t in pooled]
    if holds:
        print(f"  tutuş: medyan {st.median(holds):.0f}dk  p25 {q(holds,.25):.0f}  "
              f"p75 {q(holds,.75):.0f}")

    print("\nÇEYREK BAZINDA (net):")
    by_q = defaultdict(list)
    for t in pooled:
        dt = datetime.fromtimestamp(t["t_out"] / 1000, timezone.utc)
        by_q[f"{dt.year}Q{(dt.month - 1) // 3 + 1}"].append(t)
    for k in sorted(by_q):
        print(line(k, metrics(by_q[k], FEE_RT)))

    mid = len(pooled) // 2
    print("\nYARILAR (net):")
    print(line("ilk yarı", metrics(pooled[:mid], FEE_RT)))
    print(line("ikinci yarı", metrics(pooled[mid:], FEE_RT)))

    # ---- MFE/MAE ----
    ok = [t for t in pooled if t["mfe_R"] is not None]
    win = [t for t in ok if t["ret"] - FEE_RT > 0]
    lose = [t for t in ok if t["ret"] - FEE_RT <= 0]
    print(f"\nMFE/MAE (birim = yapısal R = giriş↔sweep-extreme; n={len(ok)}):")
    for lbl, grp in (("tümü", ok), ("kazananlar", win), ("kaybedenler", lose)):
        if not grp:
            continue
        mf, ma = [t["mfe_R"] for t in grp], [t["mae_R"] for t in grp]
        print(f"  {lbl:12s} in-trade  MFE med {st.median(mf):+5.2f}R "
              f"(p25 {q(mf,.25):+5.2f} p75 {q(mf,.75):+5.2f})   "
              f"MAE med {st.median(ma):+5.2f}R (p25 {q(ma,.25):+5.2f} p75 {q(ma,.75):+5.2f})")
    mfn = [t["mfe_nostop_R"] for t in ok]
    man = [t["mae_nostop_R"] for t in ok]
    print(f"  {'tümü':12s} no-exit   MFE med {st.median(mfn):+5.2f}R "
          f"(p75 {q(mfn,.75):+5.2f})   MAE med {st.median(man):+5.2f}R (p25 {q(man,.25):+5.2f})")
    surv = sum(1 for t in ok if t["mae_nostop_R"] > -1.0) / len(ok)
    resc = sum(1 for t in ok if t["mae_nostop_R"] <= -1.0 and t["mfe_nostop_R"] >= 1.0) / len(ok)
    rr = [t["realized_R"] for t in ok]
    print(f"  1R stop'a hiç değmeyen: {100*surv:.0f}%   |  stop yiyip 1R+ MFE yapan: "
          f"{100*resc:.0f}%   |  gerçekleşen R: ort {st.mean(rr):+.2f} med {st.median(rr):+.2f}")

    print(f"\nTrade dosyaları: {OUT_JSONL}")
    print(f"                 {OUT_CSV}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
