"""Re-measure the analyst-downgrade signal on the price series we would ACTUALLY fill against.

`binance_equity_edge.py` measured returns on Alpaca SIP bars. For the overnight bucket
(where ~2/3 of analyst notes land) SIP means thin premarket prints — NOT the book a
Binance perp order would hit. Since Binance stock perps trade 24/7, the honest venue
for that regime is the perp's own 1m klines (fapi, free, no auth).

Constraint discovered before running: equity perps were listed recently (earliest
2026-01, most later), so per-symbol kline history is 1-5 months. Each event is
therefore skipped unless its symbol was already listed at news time — the script
reports that coverage instead of silently shrinking the sample.

    python research/perp_venue_edge.py --days 365

Same reporting discipline as the SIP version: unfitted baseline, the FULL grid with a
count of positive cells, and intraday/overnight kept apart. Perp funding (8h) is not
modelled — irrelevant at ≤60m holds. Basis vs the cash equity is implicitly included,
because we measure on the perp itself. Fills still assumed at the level → UPPER bound.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "intelligence", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from intelligence.tp_sl import Bar, simulate_tp_sl, simulate_trailing  # noqa: E402
from binance_equity_edge import (  # noqa: E402
    SL_GRID, TP_GRID, classify_clean, fetch_news_for, fmt, stats,
)
from stocks_feasibility import ENTRY_LAG_S, MAX_HOLD_MIN, _headers, _keys, is_regular_session  # noqa: E402

FAPI = "https://fapi.binance.com/fapi/v1"


def equity_perps() -> dict[str, datetime]:
    """ticker -> perp listing time (onboardDate). Live, not hardcoded."""
    r = httpx.get(f"{FAPI}/exchangeInfo", timeout=30)
    r.raise_for_status()
    return {
        s["symbol"].removesuffix("USDT"): datetime.fromtimestamp(s["onboardDate"] / 1000, timezone.utc)
        for s in r.json()["symbols"]
        if s.get("underlyingType") == "EQUITY" and s.get("status") == "TRADING"
    }


def perp_bars(client: httpx.Client, ticker: str, t0: datetime, minutes: int) -> list[dict]:
    """1m klines from the perp's own book. [open_time, o, h, l, c, v, ...]"""
    start_ms = int(t0.timestamp() * 1000)
    end_ms = start_ms + (minutes + 2) * 60_000
    for _ in range(5):
        r = client.get(f"{FAPI}/klines", timeout=30, params={
            "symbol": f"{ticker}USDT", "interval": "1m",
            "startTime": start_ms, "endTime": end_ms, "limit": 500})
        if r.status_code == 429:
            time.sleep(2)
            continue
        if r.status_code != 200:
            return []
        return [{"t": int(k[0]), "o": float(k[1]), "h": float(k[2]),
                 "l": float(k[3]), "c": float(k[4]), "v": float(k[5])} for k in r.json()]
    return []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--slippage-bps", type=float, default=5.0)
    ap.add_argument("--classes", default="downgrade,upgrade")
    args = ap.parse_args()
    fee = args.slippage_bps / 10_000.0
    want = set(args.classes.split(","))

    onboard = equity_perps()
    print(f"Binance EQUITY perps: {len(onboard)}; earliest listing {min(onboard.values()):%Y-%m-%d}")

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=args.days)
    t_start = time.time()

    with httpx.Client(headers=_headers(kid, ksec)) as anews:
        news = fetch_news_for(anews, set(onboard), start, end)
    print(f"  {len(news)} headlines")

    cands: dict[str, list[dict]] = defaultdict(list)
    not_listed = defaultdict(int)
    for it in news:
        hit = classify_clean(it.get("headline", ""))
        if not hit or hit[0] not in want:
            continue
        syms = [s for s in (it.get("symbols") or []) if s in onboard]
        if not syms or len(it.get("symbols") or []) > 3:
            continue
        t0 = datetime.fromisoformat(it["created_at"].replace("Z", "+00:00"))
        if t0 < onboard[syms[0]]:
            not_listed[hit[0]] += 1  # perp did not exist yet → untradable, and no klines
            continue
        cands[hit[0]].append({"t0": t0, "symbol": syms[0], "direction": hit[1]})

    for k in sorted(want):
        print(f"  {k}: {len(cands[k])} tradable (perp already listed), "
              f"{not_listed[k]} dropped (perp not yet listed)")

    with httpx.Client() as bclient:
        for name in sorted(cands):
            if not cands[name]:
                continue
            buckets = {"intraday": defaultdict(list), "overnight": defaultdict(list)}
            skipped = 0
            for c in cands[name]:
                entry_t = c["t0"] + timedelta(seconds=ENTRY_LAG_S)
                raw = perp_bars(bclient, c["symbol"], entry_t, MAX_HOLD_MIN)
                after = [b for b in raw if b["t"] >= int(entry_t.timestamp() * 1000)]
                if len(after) < 6:
                    skipped += 1
                    continue
                entry = after[0]["o"]
                if entry <= 0:
                    skipped += 1
                    continue
                bars = [Bar(b["h"], b["l"], b["c"]) for b in after]
                sess = "intraday" if is_regular_session(c["t0"]) else "overnight"
                sign = 1.0 if c["direction"] == "bullish" else -1.0
                close5 = after[min(4, len(after) - 1)]["c"]
                buckets[sess]["baseline"].append(sign * (close5 - entry) / entry)
                for tp in TP_GRID:
                    for sl in SL_GRID:
                        r = simulate_tp_sl(bars, entry, c["direction"], tp=tp, sl=sl,
                                           max_hold_bars=MAX_HOLD_MIN)
                        buckets[sess][f"tp{tp*100:g}/sl{sl*100:g}"].append(r.ret)
                r = simulate_trailing(bars, entry, c["direction"], trail=0.005,
                                      max_hold_bars=MAX_HOLD_MIN)
                buckets[sess]["trail0.5"].append(r.ret)

            print(f"\n=== {name} on the PERP book — {len(cands[name])} events, {skipped} no-klines ===")
            for sess in ("intraday", "overnight"):
                b = buckets[sess]
                if not b.get("baseline"):
                    continue
                note = "" if sess == "intraday" else "   (perp trades 24/7 — this is a REAL price path)"
                print(f"  -- {sess}{note}")
                print(f"     BASELINE 5m (honest)  {fmt(stats(b['baseline'], fee))}")
                cells = {k: stats(v, fee) for k, v in b.items() if k.startswith("tp")}
                print("     TP/SL grid — net (PF):")
                for tp in TP_GRID:
                    row = []
                    for sl in SL_GRID:
                        s = cells[f"tp{tp*100:g}/sl{sl*100:g}"]
                        pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
                        row.append(f"{100*s['net']:+7.2f}% ({pf})".rjust(16))
                    print(f"       TP {tp*100:>4.1f}% " + " ".join(row))
                print("               " + " ".join(f"SL {sl*100:g}%".rjust(16) for sl in SL_GRID))
                vals = list(cells.values())
                pos = sum(1 for s in vals if s["net"] > 0)
                med = sorted(s["net"] for s in vals)[len(vals) // 2]
                print(f"       ↳ {pos}/{len(vals)} cells net-positive, median cell {100*med:+.2f}%")
                if b.get("trail0.5"):
                    print(f"     trail 0.5%            {fmt(stats(b['trail0.5'], fee))}")

    print(f"\ndone in {(time.time()-t_start)/60:.1f} min. Prices = Binance perp 1m klines (the venue "
          f"we'd fill on). entry = news+{ENTRY_LAG_S}s; hold ≤{MAX_HOLD_MIN}m; {args.slippage_bps:g}bps RT; "
          f"funding not modelled (≤60m holds); fills at level → UPPER bound.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
