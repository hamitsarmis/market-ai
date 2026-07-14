"""Order-flow (TFI) backtest — XAUUSDT, NVDAUSDT, BTCUSDT.

Operationalizes research/papers/2026-07-12-order-flow-lit.md for the only
retail-accessible order-flow signal: per-bar taker flow imbalance from Binance
klines (taker buy base volume, kline field 9) —

    TFI_1[t]  = (2*takerBuy[t] - vol[t]) / vol[t]            in [-1, 1]
    TFI_12[t] = (2*sum(takerBuy) - sum(vol)) / sum(vol)      over t-11..t

PRE-REGISTERED design (every cell decided before looking at any result):
  Intervals : 1m (BTC capped to last 365d for feasibility; XAU/NVDA full
              history), 5m (full history), 15m (resampled from 5m, volumes
              summed, final partial bucket dropped).
  IC table  : corr(TFI_k[t], log(open[t+1+h]/open[t+1]))  k in {1,12},
              h in {1,3,12} bars, sampled every h bars (non-overlapping);
              t = r*sqrt((n-2)/(1-r^2)).
  Strategy  : gate |TFI_1[t]| >= rolling q90 of |TFI_1| over the PREVIOUS 7 UTC
              days (daily buckets, current day excluded); direction = sign(TFI)
              (momentum) and -sign (contrarian); enter next bar open, exit at
              open h bars later, h in {1,12}; one position at a time.
  Fees      : gross, net @5bps and net @10bps taker round trip. Funding ignored
              — sub-bp for BTC/XAU horizons, but ~1bp for NVDAUSDT h=12 on 15m
              (same order as the net5 comparisons; including it only makes the
              nets worse).
  Multiplicity: momentum and contrarian cells are exact mirrors of the SAME
              trades, so the strategy grid is 18 independent looks (mirror pairs
              counted once) + 54 IC looks ~= 72. A single cell needs |z| >~ 3.2
              (Bonferroni) to mean anything on its own; grids are judged by
              cell-count and sign-consistency, not the best cell.
  Known limits (post-review): on thin 1m books (XAUUSDT, NVDAUSDT) the q90 gate
              saturates at |TFI|=1 — those 1m strategy cells trigger on
              near-empty one-sided bars and measure stale-print bounce, not
              capturable edge; read them as diagnostics only (flagged in the
              output when the median threshold >= 0.99). BTC 1m's 365d window is
              anchored at the FIRST run (cache start pinned; reruns extend the
              end forward only).

Literature prior, stated up front (Chordia-Roll-Subrahmanyam 2005; Cont et al;
Takahashi 2025): gross predictability may exist at 1m and should fade by 15m;
nothing is expected to survive taker fees at these frequencies. This script
exists to measure, not to rescue.

Execution semantics match the repo convention: signal on a CLOSED bar, fill at
the next bar's open, exit at a bar open. metrics()/sharpe_annual()/line() are
imported from mss_full_backtest so every number is computed by the already-
verified code paths.

    backend-core/.venv/bin/python research/orderflow_tfi.py
"""

from __future__ import annotations

import json
import math
import os
import statistics as st
import sys
import time
from collections import defaultdict

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from mss_full_backtest import iso, line, metrics, sharpe_annual  # noqa: E402

FAPI = "https://fapi.binance.com/fapi/v1/klines"
CACHE = os.path.join(os.path.dirname(__file__), "data", "orderflow_kl")
SYMS3 = ["XAUUSDT", "NVDAUSDT", "BTCUSDT"]
EPOCH = int(1567296000000)                       # 2019-09-01 UTC (pre-listing ok)
DAY_MS = 86_400_000
IV_MS = {"1m": 60_000, "5m": 300_000}
FEES = [("brut", 0.0), ("net5", 5e-4), ("net10", 1e-3)]
K_WINDOWS = (1, 12)
IC_HORIZONS = (1, 3, 12)
STRAT_HORIZONS = (1, 12)
Q_GATE = 0.90
WARMUP_DAYS = 7


def fetch(client: httpx.Client, sym: str, iv: str, start: int) -> list[list]:
    """All bars [t, o, h, l, c, vol, takerBuyVol] from start to now.

    Same incremental-cache + forming-bar pattern as mss_full_backtest.fetch_all:
    the last cached bar is refetched, and a bar only counts as final if it
    closed before the request that could have returned it was sent."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{sym}_{iv}.json")
    out = json.load(open(path)) if os.path.exists(path) else []
    step = IV_MS[iv]
    s = out.pop()[0] if out else start
    asof = 0.0
    while s < time.time() * 1000:
        r = None
        for a in range(6):
            try:
                t_req = time.time() * 1000
                r = client.get(FAPI, params={"symbol": sym, "interval": iv,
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
            # a bar is final only if it closed before THIS request was sent —
            # checking only against the last request's send time lets a snapshot
            # bar survive when the next batch no longer returns it
            if b[0] + step > t_req:
                continue
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]),
                            float(b[4]), float(b[5]), float(b[9])])
        s = k[-1][0] + step
        time.sleep(0.3)
    while asof and out and out[-1][0] + step > asof:
        out.pop()
    tmp = path + ".tmp"
    json.dump(out, open(tmp, "w"))
    os.replace(tmp, path)
    return out


def resample15(bars5: list[list]) -> list[list]:
    """5m -> 15m UTC buckets; o first, h max, l min, c last, vol/takerBuy summed;
    BOTH partial edge buckets dropped: the trailing one (never appended) and the
    leading one when history does not start on a 15m boundary."""
    out: list[list] = []
    cur: list | None = None
    for b in bars5:
        bkt = b[0] - (b[0] % 900_000)
        if cur is None or bkt != cur[0]:
            if cur is not None:
                out.append(cur)
            cur = [bkt, b[1], b[2], b[3], b[4], b[5], b[6]]
        else:
            cur[2] = max(cur[2], b[2])
            cur[3] = min(cur[3], b[3])
            cur[4] = b[4]
            cur[5] += b[5]
            cur[6] += b[6]
    if out and bars5 and bars5[0][0] % 900_000 != 0:
        out = out[1:]                            # leading partial bucket
    return out                                   # last bucket intentionally dropped


def tfi_series(bars: list[list], k: int) -> list[float]:
    """Rolling k-bar taker flow imbalance; 0 where the window traded no volume."""
    n = len(bars)
    if k == 1:
        return [(2 * b[6] - b[5]) / b[5] if b[5] > 0 else 0.0 for b in bars]
    out = [0.0] * n
    sv = stb = 0.0
    for i in range(n):
        sv += bars[i][5]
        stb += bars[i][6]
        if i >= k:
            sv -= bars[i - k][5]
            stb -= bars[i - k][6]
        if i >= k - 1 and sv > 0:
            out[i] = (2 * stb - sv) / sv
    return out


def gate_thresholds(bars: list[list], tfi1: list[float]) -> list[float | None]:
    """Per-bar gate: q90 of |TFI_1| over the previous WARMUP_DAYS UTC days
    (daily buckets; the bar's own day is excluded — no same-day contamination).
    None during warmup."""
    by_day: dict[int, list[float]] = defaultdict(list)
    for b, x in zip(bars, tfi1):
        by_day[b[0] // DAY_MS].append(abs(x))
    days = sorted(by_day)
    thr_day: dict[int, float] = {}
    for idx, d in enumerate(days):
        prev = days[max(0, idx - WARMUP_DAYS):idx]
        if len(prev) < WARMUP_DAYS:
            continue
        vals = sorted(v for p in prev for v in by_day[p])
        thr_day[d] = vals[min(len(vals) - 1, int(Q_GATE * len(vals)))]
    return [thr_day.get(b[0] // DAY_MS) for b in bars]


def ic_cell(bars: list[list], tfik: list[float], h: int) -> tuple | None:
    """corr(TFI_k[t], log open[t+1+h]/open[t+1]) sampled every h bars."""
    xs, ys = [], []
    i, n = 0, len(bars)
    while i + 1 + h < n:
        e, z = bars[i + 1][1], bars[i + 1 + h][1]
        if e > 0 and z > 0:
            xs.append(tfik[i])
            ys.append(math.log(z / e))
        i += h
    if len(xs) < 50 or st.pstdev(xs) == 0 or st.pstdev(ys) == 0:
        return None
    r = st.correlation(xs, ys)
    t = r * math.sqrt((len(xs) - 2) / max(1e-12, 1 - r * r))
    return r, t, len(xs)


def simulate(bars: list[list], tfi1: list[float], thr: list[float | None],
             h: int, contrarian: bool) -> list[dict]:
    """Signal on closed bar i -> enter open[i+1], exit open[i+1+h]. One position
    at a time; next signal considered from the exit bar's close onwards."""
    trades: list[dict] = []
    i, n = 0, len(bars)
    while i + 1 + h < n:
        th = thr[i]
        x = tfi1[i]
        if th is not None and th > 0 and abs(x) >= th:
            d = 1 if x > 0 else -1
            if contrarian:
                d = -d
            e, z = bars[i + 1][1], bars[i + 1 + h][1]
            if e > 0:
                trades.append({"ret": d * (z / e - 1), "t_out": bars[i + 1 + h][0]})
            i += 1 + h
        else:
            i += 1
    return trades


def cell_line(lbl: str, trades: list[dict]) -> str:
    g = metrics(trades, 0.0)
    if not g:
        return f"    {lbl:26s} n<2"
    parts = [f"    {lbl:26s} n={g['n']:<6d}"]
    for fname, fee in FEES:
        s = metrics(trades, fee)
        parts.append(f"{fname} {s['mean_bps']:+6.2f}bps t={s['t']:+5.2f}")
    s10 = metrics(trades, 1e-3)
    parts.append(f"| net10 PF {s10['pf']:4.2f} win {100*s10['win']:3.0f}% "
                 f"maxDD {s10['mdd_pp']:.1f}pp")
    return "  ".join(parts)


def main() -> int:
    now = int(time.time() * 1000)
    btc_1m_start = now - 365 * DAY_MS
    print("=" * 100)
    print("ORDER FLOW (TFI) BACKTEST — taker buy imbalance, Binance USDS-M")
    print("on-kayitli grid: 54 IC + 36 strateji hucresi (~90 bakis; tekil hucre "
          "esigi |z|>3.2, grid = isaret tutarliligiyla okunur)")
    print("beklenti (literatur): 1m'de brut sinyal olabilir, 15m'de soner; "
          "taker fee sonrasi hicbir sey yasamaz\n")

    results: dict = {}
    with httpx.Client() as c:
        for sym in SYMS3:
            datasets: dict[str, list[list]] = {}
            start_1m = btc_1m_start if sym == "BTCUSDT" else EPOCH
            print(f"[fetch] {sym} 1m ...", flush=True)
            datasets["1m"] = fetch(c, sym, "1m", start_1m)
            print(f"[fetch] {sym} 5m ...", flush=True)
            datasets["5m"] = fetch(c, sym, "5m", EPOCH)
            datasets["15m"] = resample15(datasets["5m"])

            print("=" * 100)
            for iv in ("1m", "5m", "15m"):
                bars = datasets[iv]
                if len(bars) < 5000:
                    print(f"{sym} {iv}: sadece {len(bars)} bar — atlandi")
                    continue
                step = IV_MS.get(iv, 900_000)
                gap = sum(1 for a, b in zip(bars, bars[1:]) if b[0] - a[0] > step)
                zerov = sum(1 for b in bars if b[5] <= 0)
                print(f"\n{sym} {iv}: {len(bars):,} bar  {iso(bars[0][0])[:10]} -> "
                      f"{iso(bars[-1][0])[:10]}  gap: {gap}  sifir-hacim bar: {zerov}")

                tfis = {k: tfi_series(bars, k) for k in K_WINDOWS}
                print("  IC  corr(TFI_k[t], fwd log-ret over h):")
                for k in K_WINDOWS:
                    row = [f"    k={k:<2d}"]
                    for h in IC_HORIZONS:
                        cell = ic_cell(bars, tfis[k], h)
                        row.append(f"h={h}: r={cell[0]:+.4f} t={cell[1]:+6.2f} "
                                   f"n={cell[2]}" if cell else f"h={h}: n<50")
                    print("   ".join(row))

                thr = gate_thresholds(bars, tfis[1])
                med_thr = st.median([x for x in thr if x is not None]) if any(
                    x is not None for x in thr) else float("nan")
                sat = "  [UYARI: esik doymus (~1.0) — stale-print, kenar sayma]" \
                    if med_thr >= 0.99 else ""
                print(f"  STRATEJI (gate |TFI_1| >= onceki-7-gun q90, medyan esik "
                      f"{med_thr:.3f}{sat}; giris t+1 open, cikis t+1+h open):")
                for contrarian in (False, True):
                    mode = "contra" if contrarian else "momentum"
                    for h in STRAT_HORIZONS:
                        tr = simulate(bars, tfis[1], thr, h, contrarian)
                        lbl = f"{mode} h={h}"
                        print(cell_line(lbl, tr))
                        s10 = metrics(tr, 1e-3)
                        results[f"{sym}|{iv}|{mode}|h{h}"] = {
                            "n": s10["n"] if s10 else len(tr),
                            "gross_bps": round(metrics(tr, 0.0)["mean_bps"], 2) if s10 else None,
                            "net10_bps": round(s10["mean_bps"], 2) if s10 else None,
                            "t_gross": round(metrics(tr, 0.0)["t"], 2) if s10 else None,
                        }
                        if s10 and s10["n"] >= 30:
                            sa, nd = sharpe_annual(tr, 1e-3)
                            results[f"{sym}|{iv}|{mode}|h{h}"]["sharpe_ann_net10"] = (
                                round(sa, 2) if sa is not None else None)

    out = os.path.join(os.path.dirname(__file__), "data", "orderflow_tfi_results.json")
    json.dump(results, open(out, "w"), indent=1)
    print(f"\nhucre ozeti: {out}")
    # momentum/contra are mirrors of the same trades: count PAIRS (18 looks),
    # a pair is positive if either side is net-positive
    pairs: dict[str, bool] = {}
    for key, v in results.items():
        if v["net10_bps"] is None:
            continue
        base = key.replace("|momentum|", "|X|").replace("|contra|", "|X|")
        pairs[base] = pairs.get(base, False) or v["net10_bps"] > 0
    print(f"net@10bps pozitif hucre (ayna ciftleri tek sayilir): "
          f"{sum(pairs.values())}/{len(pairs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
