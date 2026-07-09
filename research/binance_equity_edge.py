"""Does an analyst-rating edge survive inside the Binance-tradable stock universe?

Step 1 (research/stocks_feasibility.py, 45 days) found an `upgrade` intraday edge
(PF 1.51) — but only in tickers with NO Binance perp, and the Binance-tradable subset
had n=11, far too small to conclude anything. This runs the same measurement over a
1-year archive, restricted to the 105 EQUITY perps Binance actually lists, so the
venue-constrained question gets a real sample (~100 upgrades, ~300 downgrades).

Why it's fast: the news API accepts a `symbols` filter, so we pull ~6k headlines/45d
for those tickers instead of walking the full ~24k/45d firehose (20x less).

No LLM calls (regex classes). Alpaca free tier. Every number is an UPPER bound:
TP/SL fills are assumed at the level, and no perp basis/funding is modelled.

    python research/binance_equity_edge.py --days 365

Reporting rules, to avoid fooling ourselves:
- The BASELINE (fixed 5m exit, no fitted knobs) is the honest number.
- The TP/SL grid's best cell is reported but flagged: it is the max of N cells, so
  it is upward-biased by selection. Do not quote it as "the" result.
- intraday and overnight are never mixed (overnight = opening-gap regime).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "intelligence", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from intelligence.tp_sl import Bar, simulate_tp_sl, simulate_trailing  # noqa: E402
from stocks_feasibility import (  # noqa: E402
    ENTRY_LAG_S, MAX_HOLD_MIN, NEWS_URL, _get, _headers, _keys,
    fetch_bars, is_regular_session,
)

TP_GRID = [0.005, 0.008, 0.012, 0.020]
SL_GRID = [0.003, 0.005, 0.008, 0.012]

# Ratings that are NOT a directional buy/sell despite the verb "upgrade"/"downgrade".
# "Upgrades X to Neutral" is not a bullish call; excluding these de-noises the class.
NEUTRAL_TARGETS = re.compile(
    r"\bto\s+(neutral|hold|market\s*perform|equal[- ]weight|sector\s*perform|in[- ]line|peer\s*perform)\b",
    re.I,
)
UPGRADE_RE = re.compile(r"\b(upgrade[sd]?|raises? (to )?(buy|overweight|outperform))\b", re.I)
DOWNGRADE_RE = re.compile(
    r"\b(downgrade[sd]?|cuts? (to )?(sell|underweight|underperform))\b", re.I
)


def classify_clean(headline: str) -> tuple[str, str] | None:
    """Directional analyst calls only. Returns (class, direction) or None."""
    if NEUTRAL_TARGETS.search(headline):
        return None  # rating change, but not a directional call
    if UPGRADE_RE.search(headline):
        return "upgrade", "bullish"
    if DOWNGRADE_RE.search(headline):
        return "downgrade", "bearish"
    return None


def binance_equity_tickers(client: httpx.Client) -> set[str]:
    """The tickers Binance actually lists as USDⓈ-M EQUITY perps (live, not hardcoded)."""
    r = client.get("https://fapi.binance.com/fapi/v1/exchangeInfo", timeout=30)
    r.raise_for_status()
    return {
        s["symbol"].removesuffix("USDT")
        for s in r.json()["symbols"]
        if s.get("underlyingType") == "EQUITY" and s.get("status") == "TRADING"
    }


def fetch_news_for(client, tickers: set[str], start: datetime, end: datetime) -> list[dict]:
    out, token = [], None
    syms = ",".join(sorted(tickers))
    while True:
        p = {"start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "limit": 50, "sort": "asc", "symbols": syms}
        if token:
            p["page_token"] = token
        r = _get(client, NEWS_URL, p)
        if r is None or r.status_code != 200:
            print(f"  (news stopped at {len(out)}: {r.status_code if r else 'retries'})", file=sys.stderr)
            return out
        d = r.json()
        out.extend(d.get("news", []))
        token = d.get("next_page_token")
        if len(out) % 2000 < 50:
            print(f"  … {len(out)} headlines", file=sys.stderr)
        if not token:
            return out


def stats(rets: list[float], fee: float) -> dict:
    n = len(rets)
    if n == 0:
        return {"n": 0, "net": 0.0, "win": 0.0, "pf": None, "mean": 0.0}
    net = [r - fee for r in rets]
    wins = [r for r in net if r > 0]
    gl = -sum(r for r in net if r < 0)
    gp = sum(wins)
    return {"n": n, "net": sum(rets) - n * fee, "win": len(wins) / n,
            "pf": (gp / gl) if gl > 0 else None, "mean": sum(rets) / n}


def fmt(s: dict) -> str:
    if s["n"] == 0:
        return "n=0"
    pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
    return (f"n={s['n']:<4d} net {100*s['net']:+8.2f}%  mean {100*s['mean']:+.3f}%  "
            f"win {100*s['win']:3.0f}%  PF {pf}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--slippage-bps", type=float, default=5.0)
    ap.add_argument("--min-price", type=float, default=5.0)
    args = ap.parse_args()
    fee = args.slippage_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=args.days)
    t_start = time.time()

    with httpx.Client(headers=_headers(kid, ksec)) as client:
        tickers = binance_equity_tickers(client)
        print(f"Binance EQUITY perps: {len(tickers)} tickers")
        print(f"archive {start:%Y-%m-%d} → {end:%Y-%m-%d} (symbol-filtered)…")
        news = fetch_news_for(client, tickers, start, end)
        print(f"  {len(news)} headlines for those tickers")

        cands = defaultdict(list)
        for it in news:
            hit = classify_clean(it.get("headline", ""))
            if not hit:
                continue
            syms = [s for s in (it.get("symbols") or []) if s in tickers]
            if not syms or len(it.get("symbols") or []) > 3:
                continue
            cands[hit[0]].append({
                "t0": datetime.fromisoformat(it["created_at"].replace("Z", "+00:00")),
                "symbol": syms[0], "direction": hit[1], "headline": it["headline"],
            })
        print("  directional candidates: " + ", ".join(f"{k}={len(v)}" for k, v in sorted(cands.items())))

        for name in sorted(cands):
            buckets = {"intraday": defaultdict(list), "overnight": defaultdict(list)}
            skipped = illiquid = 0
            for i, c in enumerate(cands[name], 1):
                if i % 100 == 0:
                    print(f"  {name}: {i}/{len(cands[name])} bars…", file=sys.stderr)
                entry_t = c["t0"] + timedelta(seconds=ENTRY_LAG_S)
                raw = fetch_bars(client, c["symbol"], entry_t, MAX_HOLD_MIN)
                after = [b for b in raw
                         if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) >= entry_t]
                if len(after) < 6:
                    skipped += 1
                    continue
                entry = after[0]["o"]
                if entry < args.min_price:
                    illiquid += 1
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

            print(f"\n=== {name} ({cands[name][0]['direction']}) — "
                  f"{len(cands[name])} headlines, {skipped} no-bars, {illiquid} sub-${args.min_price:g} ===")
            for sess in ("intraday", "overnight"):
                b = buckets[sess]
                if not b.get("baseline"):
                    continue
                warn = "" if sess == "intraday" else "   ⚠ opening-gap regime; stops are fiction"
                print(f"  -- {sess}{warn}")
                print(f"     BASELINE 5m (honest)  {fmt(stats(b['baseline'], fee))}")
                cells = [(k, stats(v, fee)) for k, v in b.items() if k.startswith("tp")]
                if cells:
                    # FULL grid. A single good cell is a fitted fluke; a grid that is
                    # positive nearly everywhere is a real exit effect (this is the test
                    # that validated the crypto exploit strategy — 9/9 beat baseline).
                    print("     TP/SL grid — net (PF):")
                    for tp in TP_GRID:
                        row = []
                        for sl in SL_GRID:
                            s = dict(cells)[f"tp{tp*100:g}/sl{sl*100:g}"]
                            pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
                            row.append(f"{100*s['net']:+7.2f}% ({pf})".rjust(16))
                        print(f"       TP {tp*100:>4.1f}% " + " ".join(row))
                    print("               " + " ".join(f"SL {sl*100:g}%".rjust(16) for sl in SL_GRID))
                    pos = sum(1 for _, s in cells if s["net"] > 0)
                    pf1 = sum(1 for _, s in cells if (s["pf"] or 99) > 1.0)
                    med = sorted(s["net"] for _, s in cells)[len(cells) // 2]
                    print(f"       ↳ {pos}/{len(cells)} cells net-positive, {pf1}/{len(cells)} PF>1, "
                          f"median cell {100*med:+.2f}%")
                if b.get("trail0.5"):
                    print(f"     trail 0.5%            {fmt(stats(b['trail0.5'], fee))}")

    print(f"\ndone in {(time.time()-t_start)/60:.1f} min. entry = news+{ENTRY_LAG_S}s (first 1m bar open); "
          f"hold ≤{MAX_HOLD_MIN}m; cost {args.slippage_bps:g}bps RT; TP/SL fill at level; "
          f"perp basis/funding NOT modelled → UPPER bound.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
