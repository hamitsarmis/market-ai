"""Step 1 feasibility: is there edge in "narrative catalyst" stock news?

Answers ONE question before any port work is done: if we entered a US stock ~15s
after a Benzinga headline of a given class (CEO endorsement, analyst upgrade, price
target raise, downgrade), would we have made money on a minute-scale hold?

Deliberately does NOT call an LLM. Candidate headlines are selected by regex, so a
90-day archive costs zero Claude quota. If an edge shows up, the interpreter comes
later for precision. (In crypto we built the system first and only then discovered
macro_regime/regulation had no edge — this inverts that order.)

Reuses ``intelligence.tp_sl`` — the exact exit simulator the crypto backtests use.

Data: Alpaca free tier — Benzinga news archive + 1m SIP bars (queried >15min old,
which the free plan allows). Keys from .env (never printed).

    python research/stocks_feasibility.py --days 90
    python research/stocks_feasibility.py --days 30 --slippage-bps 10

Honest caveats, enforced in the output:
- Overnight/pre-market headlines are reported SEPARATELY: the move happens as an
  opening gap, so a 0.5% stop is fiction there.
- TP/SL fills are assumed exactly at the level. Real fills slip. --slippage-bps
  charges a round-trip cost so you can see how fast the edge dies.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import time

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "intelligence", "src"))
from intelligence.tp_sl import Bar, simulate_tp_sl, simulate_trailing  # noqa: E402

NEWS_URL = "https://data.alpaca.markets/v1beta1/news"
BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
ET = ZoneInfo("America/New_York")

ENTRY_LAG_S = 15  # our measured interpreter latency (news -> structured signal)
MAX_HOLD_MIN = 60
TP_GRID = [0.005, 0.008, 0.012]
SL_GRID = [0.003, 0.005, 0.008]

# Event classes, by headline regex. `dir` is the bias the class implies.
# Kept narrow on purpose: precision over recall for a feasibility read.
CLASSES: dict[str, tuple[str, str]] = {
    "endorsement": (
        r"\b(next trillion|trillion[- ]dollar|calls .* (best|top)|praises|backs|"
        r"bullish on|says .* is the (next|future))\b",
        "bullish",
    ),
    "upgrade": (r"\b(upgrade[sd]?|raises? (to )?(buy|overweight|outperform))\b", "bullish"),
    "price_target_raise": (r"\b(price target (raise|hike|boost)|raises price target|pt raised)\b", "bullish"),
    "downgrade": (r"\b(downgrade[sd]?|cuts? (to )?(sell|underweight|underperform)|"
                  r"lowers price target|price target cut)\b", "bearish"),
}


def _keys() -> tuple[str, str]:
    env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
    kid = ksec = None
    with open(env_path) as f:
        for line in f:
            if line.startswith("ALPACA_API_KEY_ID="):
                kid = line.split("=", 1)[1].strip()
            elif line.startswith("ALPACA_API_SECRET_KEY="):
                ksec = line.split("=", 1)[1].strip()
    if not kid or not ksec:
        sys.exit("error: ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY missing from .env")
    return kid, ksec


def _headers(kid: str, ksec: str) -> dict:
    return {"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec}


def _get(client: httpx.Client, url: str, params: dict, *, tries: int = 6) -> httpx.Response | None:
    """GET with backoff on 429. The free plan allows 200 req/min; a long archive walk
    trips it, so back off rather than dying half-way through the measurement."""
    delay = 1.0
    for _ in range(tries):
        r = client.get(url, params=params, timeout=30)
        if r.status_code == 429:
            time.sleep(delay)
            delay = min(delay * 2, 30.0)
            continue
        return r
    return None


def classify(headline: str) -> tuple[str, str] | None:
    h = headline.lower()
    for name, (pattern, direction) in CLASSES.items():
        if re.search(pattern, h):
            return name, direction
    return None


def fetch_news(client: httpx.Client, start: datetime, end: datetime) -> list[dict]:
    """Page through the Benzinga archive for the window."""
    out, token = [], None
    while True:
        params = {
            "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "limit": 50,  # API caps news pages at 50
            "sort": "asc",
        }
        if token:
            params["page_token"] = token
        r = _get(client, NEWS_URL, params)
        if r is None or r.status_code != 200:
            print(f"  (news fetch stopped at {len(out)} headlines: "
                  f"{r.status_code if r else 'retries exhausted'})", file=sys.stderr)
            return out
        data = r.json()
        out.extend(data.get("news", []))
        token = data.get("next_page_token")
        if not token:
            return out
        if len(out) % 1000 < 50:
            print(f"  … {len(out)} headlines", file=sys.stderr)
        if len(out) > 40_000:  # safety valve
            print(f"  (stopping at {len(out)} headlines)", file=sys.stderr)
            return out


def fetch_bars(client: httpx.Client, symbol: str, t0: datetime, minutes: int) -> list[dict]:
    start = t0.strftime("%Y-%m-%dT%H:%M:%SZ")
    end = (t0 + timedelta(minutes=minutes + 2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = _get(client, BARS_URL,
             {"symbols": symbol, "timeframe": "1Min", "start": start, "end": end,
              "feed": "sip", "limit": 500})
    if r is None or r.status_code != 200:
        return []
    return r.json().get("bars", {}).get(symbol, [])


def is_regular_session(t: datetime) -> bool:
    """US regular session, 9:30-16:00 ET, weekdays. Anything else gaps on the open."""
    et = t.astimezone(ET)
    if et.weekday() >= 5:
        return False
    open_ = et.replace(hour=9, minute=30, second=0, microsecond=0)
    close = et.replace(hour=16, minute=0, second=0, microsecond=0)
    # need MAX_HOLD_MIN of runway inside the session for the exit sim to be meaningful
    return open_ <= t.astimezone(ET) <= close - timedelta(minutes=MAX_HOLD_MIN)


def stats(rets: list[float], fee: float) -> dict:
    n = len(rets)
    if n == 0:
        return {"n": 0, "net": 0.0, "win_rate": 0.0, "pf": None, "mean": 0.0}
    net = [r - fee for r in rets]
    wins = [r for r in net if r > 0]
    losses = [r for r in net if r < 0]
    gp, gl = sum(wins), -sum(losses)
    return {
        "n": n,
        "net": sum(rets) - n * fee,
        "win_rate": len(wins) / n,
        "pf": (gp / gl) if gl > 0 else None,
        "mean": sum(rets) / n,
    }


def fmt(s: dict) -> str:
    if s["n"] == 0:
        return "n=0"
    pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
    return (f"n={s['n']:<4d} net {100*s['net']:+7.2f}%  mean {100*s['mean']:+.3f}%  "
            f"win {100*s['win_rate']:3.0f}%  PF {pf}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=90, help="archive lookback")
    p.add_argument("--slippage-bps", type=float, default=5.0, help="round-trip cost, bps")
    p.add_argument("--max-per-class", type=int, default=120, help="cap bar fetches per class")
    args = p.parse_args()
    fee = args.slippage_bps / 10_000.0

    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)  # free tier: >15m old
    start = end - timedelta(days=args.days)

    with httpx.Client(headers=_headers(kid, ksec)) as client:
        print(f"fetching Benzinga archive {start:%Y-%m-%d} → {end:%Y-%m-%d} …")
        news = fetch_news(client, start, end)
        print(f"  {len(news)} headlines")

        # select candidates
        cands: dict[str, list[dict]] = defaultdict(list)
        for item in news:
            hit = classify(item.get("headline", ""))
            if not hit:
                continue
            name, direction = hit
            syms = item.get("symbols") or []
            if not syms or len(syms) > 3:  # >3 symbols = roundup/noise, not a single catalyst
                continue
            cands[name].append({
                "t0": datetime.fromisoformat(item["created_at"].replace("Z", "+00:00")),
                "symbol": syms[0],
                "direction": direction,
                "headline": item["headline"],
            })
        print("  candidates: " + ", ".join(f"{k}={len(v)}" for k, v in sorted(cands.items())) or "  none")

        # measure
        for name in sorted(cands):
            items = cands[name][: args.max_per_class]
            buckets: dict[str, dict[str, list[float]]] = {
                "intraday": defaultdict(list), "overnight": defaultdict(list)
            }
            skipped = 0
            for c in items:
                entry_t = c["t0"] + timedelta(seconds=ENTRY_LAG_S)
                raw = fetch_bars(client, c["symbol"], entry_t, MAX_HOLD_MIN)
                bars_after = [b for b in raw
                              if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) >= entry_t]
                if len(bars_after) < 6:
                    skipped += 1
                    continue
                entry = bars_after[0]["o"]
                if entry <= 0:
                    skipped += 1
                    continue
                bars = [Bar(b["h"], b["l"], b["c"]) for b in bars_after]
                sess = "intraday" if is_regular_session(c["t0"]) else "overnight"

                sign = 1.0 if c["direction"] == "bullish" else -1.0
                close5 = bars_after[min(4, len(bars_after) - 1)]["c"]
                buckets[sess]["baseline_5m"].append(sign * (close5 - entry) / entry)
                for tp in TP_GRID:
                    for sl in SL_GRID:
                        r = simulate_tp_sl(bars, entry, c["direction"], tp=tp, sl=sl,
                                           max_hold_bars=MAX_HOLD_MIN)
                        buckets[sess][f"tp{tp*100:g}_sl{sl*100:g}"].append(r.ret)
                r = simulate_trailing(bars, entry, c["direction"], trail=0.005,
                                      max_hold_bars=MAX_HOLD_MIN)
                buckets[sess]["trail0.5"].append(r.ret)

            print(f"\n=== {name}  ({CLASSES[name][1]}) "
                  f"[{len(items)} headlines, {skipped} skipped: no bars] ===")
            for sess in ("intraday", "overnight"):
                b = buckets[sess]
                if not b.get("baseline_5m"):
                    continue
                note = "" if sess == "intraday" else "   ⚠ gap risk — stops are fiction here"
                print(f"  -- {sess}{note}")
                print(f"     baseline 5m   {fmt(stats(b['baseline_5m'], fee))}")
                best = max(
                    ((k, stats(v, fee)) for k, v in b.items() if k.startswith("tp")),
                    key=lambda kv: kv[1]["net"], default=None,
                )
                if best:
                    print(f"     best {best[0]:<14s}{fmt(best[1])}")
                if b.get("trail0.5"):
                    print(f"     trail 0.5%    {fmt(stats(b['trail0.5'], fee))}")

    print(f"\n(entry = news + {ENTRY_LAG_S}s, first 1m bar open; hold ≤{MAX_HOLD_MIN}m; "
          f"cost {args.slippage_bps:g}bps round-trip; TP/SL fill at level — an UPPER bound)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
