"""The two REAL-MONEY news-spike bots, measured on the configs they actually run.

These are not shadows. xau-news-bot and xag-news-bot place live orders on a real
Binance futures account. (Balance, notional and leverage are deliberately not
written here — they live in the private logs under research/data/, which is
gitignored. What matters for the measurement is the ratio, and it is aggressive:
one 2% stop is a large fraction of the account.)

WHAT THE BOTS CLAIM. news_bot.py's own docstring: "1s backtest Jan-Jul 2026,
XAGUSDT: n=14, avg +0.61%/t net, PF 7.3; fills assumed at bar opens — real spread
cost unmeasured". Two problems with resting real money on that line:

  n=14, PF 7.3. This project spent a day establishing what that combination is
  worth: on PAXG, a PF above 20 appears in 4% of randomly chosen 17-day windows
  and reaches 69 at the extreme. Fourteen trades cannot distinguish an edge from
  a coin.

  The live XAU bot does not run the tested config. The test was XAGUSDT at a 0.2%
  trigger, 1% stop, 2% target, 60-second hold. The XAU bot runs a 0.054% trigger
  (a quarter of it), a 2% stop, NO target, a breakeven arm at 0.75%, and holds
  until 16:00 ET. That is a different strategy on a different instrument, derived
  from the tested one — and it is the one that just traded real money.

THE RULE (ported from news_bot.py, unchanged):
  On weekdays, take the FIRST adjacent-second mid-price move >= TRIGGER whose
  trigger second falls in the minute beginning 08:30 or 14:00 America/New_York.
  Enter WITH the move at market. Arm a stop at -SL. Optionally a target at +TP.
  Optionally, once favourable excursion reaches BE_ARM, replace the stop with one
  at entry. Flatten at entry+HOLD seconds, or at an ET wall-clock time.
  One trade per window, max.

WHAT THIS MEASURES THAT THE ORIGINAL DID NOT:
  - the ACTUAL live configs, both of them, over ALL the 1s data that exists
    (XAU: Dec 2025 - Jul 2026 from Binance's 1s archive; XAG: Jan - Jun 2026, 1s
    bars rebuilt from the aggTrades archive, since Binance publishes no 1s klines
    for XAG).
  - the REAL fee. Not an assumption: the one live trade paid $3.21 on $4,005 of
    notional = 8.0bps round trip. That is what is charged here.
  - the spread the original explicitly left unmeasured. A market order pays it.
    The 1s bars carry no book, so the live trade's own print is used: entry 4041.91
    against a mid of 4035.98 — the bot paid 14.7bps of slippage getting in, on the
    single most liquid metal perp Binance lists, during the calmest possible entry.
    Both a 0bps and a 15bps slippage column are shown; the truth is not the 0.

    backend-core/.venv/bin/python research/news_spike_backtest.py
"""

from __future__ import annotations

import glob
import gzip
import math
import os
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
DATA = "/home/kali/pump_detector/xau/data"
WINDOWS = ((8, 30), (14, 0))
FEE_RT = 8.0e-4                 # 8bps — MEASURED on the live fill, not assumed
SLIP = 15e-4                    # 15bps — MEASURED on the live entry (4041.91 vs mid 4035.98)

# the configs the bots ACTUALLY run, read off their live logs
CONFIGS = {
    "XAUUSDT (canli bot)": dict(sym="XAUUSDT", trigger=0.00054, sl=0.02, tp=0.0,
                                be_arm=0.0075, exit="et1600", hold=None),
    "XAGUSDT (canli bot)": dict(sym="XAGUSDT", trigger=0.002, sl=0.01, tp=0.02,
                                be_arm=0.0, exit="hold", hold=60),
}


def load_1s(sym: str) -> list[tuple[int, float, float, float, float]]:
    """(sec, o, h, l, c) from the 1s files. The two symbols carry DIFFERENT units:
    the XAU files were built by pump_detector's own build_1s.py and their first
    column is already SECONDS (with a header row); the XAG files were rebuilt here
    from the aggTrades archive and carry MILLISECONDS. Reading both with one
    hardcoded divisor silently produced 1970 timestamps and zero signals — so the
    unit is detected from the magnitude rather than assumed."""
    out = []
    for p in sorted(glob.glob(os.path.join(DATA, f"{sym}-1s-*.csv.gz"))):
        with gzip.open(p, "rt") as f:
            for ln in f:
                x = ln.split(",")
                try:
                    t = int(float(x[0]))
                    sec = t // 1000 if t > 1e11 else t      # ms vs s
                    out.append((sec, float(x[1]), float(x[2]),
                                float(x[3]), float(x[4])))
                except (ValueError, IndexError):
                    continue                                # header row
    out.sort()
    return out


def window_of(sec: int) -> str | None:
    dt = datetime.fromtimestamp(sec, ET)
    if dt.weekday() >= 5:
        return None
    for h, m in WINDOWS:
        if dt.hour == h and dt.minute == m:
            return f"{dt.date()}-{h:02d}{m:02d}"
    return None


def run(cfg: dict, bars: list) -> list[dict]:
    """news_bot.on_tick + open_trade + manage, on 1s bars."""
    idx = {b[0]: i for i, b in enumerate(bars)}
    closes = {b[0]: b[4] for b in bars}
    trades, done = [], set()

    for i, (sec, o, h, l, c) in enumerate(bars):
        key = window_of(sec)
        if key is None or key in done:
            continue
        c0 = closes.get(sec - 1)
        if c0 is None or c0 <= 0:
            continue
        move = c / c0 - 1.0                       # the just-completed second's move
        if abs(move) < cfg["trigger"]:
            continue
        done.add(key)

        d = 1 if move > 0 else -1
        j = i + 1                                  # enter at the NEXT second's open
        if j >= len(bars):
            continue
        e = bars[j][1]
        sl = e * (1 - d * cfg["sl"])
        tp = e * (1 + d * cfg["tp"]) if cfg["tp"] > 0 else None

        if cfg["exit"] == "hold":
            deadline = bars[j][0] + cfg["hold"]
        else:                                      # et1600
            dt = datetime.fromtimestamp(bars[j][0], ET)
            deadline = int(datetime.combine(dt.date(), dtime(16, 0),
                                            tzinfo=ET).timestamp())

        armed = False
        px = tag = None
        k = j
        while k < len(bars) and bars[k][0] <= deadline:
            _, bo, bh, bl, bc = bars[k]
            hit_sl = (bl <= sl) if d > 0 else (bh >= sl)
            hit_tp = tp is not None and ((bh >= tp) if d > 0 else (bl <= tp))
            if hit_sl and hit_tp:                  # within one second, assume the worst
                px, tag = sl, ("be" if armed else "sl")
                break
            if hit_sl:
                px, tag = sl, ("be" if armed else "sl")
                break
            if hit_tp:
                px, tag = tp, "tp"
                break
            if cfg["be_arm"] > 0 and not armed:
                fav = d * ((bh if d > 0 else bl) - e) / e
                if fav >= cfg["be_arm"]:
                    sl = e                          # stop pulled to entry
                    armed = True
            k += 1
        if px is None:                              # deadline
            px = bars[min(k, len(bars) - 1)][4]
            tag = "time"

        ret = d * (px - e) / e
        # MFE/MAE over the bars actually held
        mfe = mae = 0.0
        for m in range(j, min(k + 1, len(bars))):
            bh, bl = bars[m][2], bars[m][3]
            mfe = max(mfe, d * ((bh if d > 0 else bl) - e) / e)
            mae = min(mae, d * ((bl if d > 0 else bh) - e) / e)
        if tag in ("sl", "be", "tp"):               # cap at the fill: flat beyond it
            mfe = min(mfe, ret) if tag == "tp" else mfe
            mae = max(mae, ret) if tag in ("sl", "be") else mae

        trades.append({"key": key, "dir": d, "trig": 100 * move, "entry": e,
                       "exit": px, "tag": tag, "ret": ret,
                       "hold_s": bars[min(k, len(bars) - 1)][0] - bars[j][0],
                       "mfe": 1e4 * mfe, "mae": 1e4 * mae,
                       "date": str(datetime.fromtimestamp(sec, ET).date())})
    return trades


def stats(rets: list[float]) -> dict | None:
    n = len(rets)
    if n < 2:
        return None
    w = [r for r in rets if r > 0]
    lo = [-r for r in rets if r < 0]
    mean, sd = st.mean(rets), st.stdev(rets)
    eq = peak = mdd = 0.0
    for r in rets:
        eq += r
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    return {"n": n, "win": len(w) / n, "mean_pct": 100 * mean, "tot_pct": 100 * sum(rets),
            "pf": (sum(w) / sum(lo)) if lo else float("inf"),
            "t": mean / (sd / math.sqrt(n)) if sd else 0.0, "mdd": 100 * mdd}


def row(lbl: str, s: dict | None) -> str:
    if not s:
        return f"  {lbl:34s} n<2"
    pf = "  inf" if s["pf"] == float("inf") else f"{s['pf']:5.2f}"
    return ("  {:34s} n={:<3d} win {:3.0f}%  ort {:+7.3f}%  tot {:+8.2f}%  PF {:5s}"
            "  t={:+5.2f}  maxDD {:6.2f}%".format(
                lbl, s["n"], 100 * s["win"], s["mean_pct"], s["tot_pct"], pf,
                s["t"], s["mdd"]))


def main() -> int:
    print("=" * 116)
    print("HABER-SICRAMA BOTLARI — GERCEK PARA, CANLI CONFIG'LERLE OLCUM")
    print("botun kendi iddiasi: 'XAGUSDT n=14, +0.61%/t net, PF 7.3, spread olculmedi'")
    print(f"burada: TUM 1s veri, GERCEK ucret ({1e4*FEE_RT:.0f}bps, canli fill'den) ve "
          f"GERCEK slipaj ({1e4*SLIP:.0f}bps, canli giristen)\n")

    for lbl, cfg in CONFIGS.items():
        bars = load_1s(cfg["sym"])
        if len(bars) < 100_000:
            print(f"### {lbl}: sadece {len(bars):,} bar — atlandi\n")
            continue
        d0 = datetime.fromtimestamp(bars[0][0], timezone.utc).date()
        d1 = datetime.fromtimestamp(bars[-1][0], timezone.utc).date()
        tr = run(cfg, bars)
        print(f"### {lbl}")
        print(f"  veri: {len(bars):,} x 1s bar  ({d0} → {d1})")
        print(f"  config: tetik {100*cfg['trigger']:.3f}% | SL {100*cfg['sl']:.1f}%"
              f" | TP {100*cfg['tp']:.1f}% | BE {100*cfg['be_arm']:.2f}%"
              f" | cikis {cfg['exit']}{f' {cfg[chr(104)+chr(111)+chr(108)+chr(100)]}s' if cfg['hold'] else ''}")
        if not tr:
            print("  sinyal yok\n")
            continue
        g = [t["ret"] for t in tr]
        n1 = [t["ret"] - FEE_RT for t in tr]
        n2 = [t["ret"] - FEE_RT - SLIP for t in tr]
        print(row("  brüt", stats(g)))
        print(row(f"  net (fee {1e4*FEE_RT:.0f}bps)", stats(n1)))
        print(row(f"  NET (fee + slipaj {1e4*SLIP:.0f}bps)", stats(n2)))
        tags: dict = defaultdict(int)
        for t in tr:
            tags[t["tag"]] += 1
        print(f"    cikislar: {dict(tags)} | long {sum(1 for t in tr if t['dir']>0)}"
              f"/short {sum(1 for t in tr if t['dir']<0)}"
              f" | MFE med {st.median([t['mfe'] for t in tr]):+.0f}bps"
              f" | MAE med {st.median([t['mae'] for t in tr]):+.0f}bps")
        s2 = stats(n2)
        if s2 and s2["n"] >= 4:
            nn = sorted(n2, reverse=True)
            tot = sum(n2)
            if tot > 0:
                print(f"    en iyi 3 trade toplamin %{100*sum(nn[:3])/tot:.0f}'i")
            half = len(n2) // 2
            print(row("    ilk yari (NET)", stats(n2[:half])))
            print(row("    ikinci yari (NET)", stats(n2[half:])))
        print(f"\n    {'tarih':11s} {'pencere':6s} {'yön':6s} {'tetik':>7s} {'çıkış':6s}"
              f" {'brüt':>8s} {'NET':>8s} {'MFE':>8s} {'MAE':>8s} {'tutuş':>8s}")
        for t in tr:
            print(f"    {t['date']:11s} {t['key'][-4:]:6s} {'LONG' if t['dir']>0 else 'SHORT':6s}"
                  f" {t['trig']:+6.3f}% {t['tag']:6s} {100*t['ret']:+7.3f}%"
                  f" {100*(t['ret']-FEE_RT-SLIP):+7.3f}% {t['mfe']:+7.0f}b {t['mae']:+7.0f}b"
                  f" {t['hold_s']:6d}s")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
