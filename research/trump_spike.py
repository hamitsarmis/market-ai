"""Do Trump headlines produce a tradable SPIKE — and can we catch it?

Everything measured so far tested the LLM's DIRECTION call. The user's hypothesis is
different and was never tested: Trump statements move the market hard, and you profit by
catching the MOVE, not by predicting its sign.

Two questions, both answerable from data already in Postgres (zero LLM, zero cost):

  1. VOLATILITY. Is |5m return| after a Trump headline larger than after a random
     headline? If not, there is no spike to catch and the idea dies here.
  2. DIRECTION. Does the interpreter's bullish/bearish call beat a coin flip on these?
     If volatility is high but direction is noise, then the right instrument is not a
     directional trade — it's a breakout follow (enter whichever way price breaks).

Only liquid instruments (BTCUSDT / ETHUSDT), because the whole exploit result collapsed
once capacity was accounted for.

    docker compose exec backend python /path/to/trump_spike.py
"""

from __future__ import annotations

import asyncio
import re
import statistics as st
import sys
from datetime import timezone

from backend.db.base import dispose_engine
from backend.db.repositories import SqlAlchemyRepository

LIQUID = {"BTCUSDT", "ETHUSDT"}

# Trump statements that plausibly move risk assets. Excludes "Eric Trump's bitcoin bet",
# billboards, and roundups — those mention the name without being a policy signal.
MARKET_MOVING = re.compile(
    r"\b(tariff|tariffs|ceasefire|cease-fire|war|strike|iran|china|fed|powell|rate|rates|"
    r"sanction|sanctions|ban|reserve|stockpile|regulat|executive order|"
    r"crypto|bitcoin|deal|trade war|nuclear)\b",
    re.I,
)
IS_TRUMP = re.compile(r"\btrump\b", re.I)
BY_TRUMP = re.compile(r"@realDonaldTrump", re.I)


def horizons(o) -> dict:
    return {h: o.get(h) for h in ("5m", "15m", "1h", "4h") if isinstance(o.get(h), (int, float))}


def describe(label: str, rets: list[float]) -> None:
    """rets are RAW (unsigned by direction) — we want the size of the move."""
    if len(rets) < 5:
        print(f"  {label:34s} n={len(rets)} (too few)")
        return
    absr = [abs(r) for r in rets]
    absr.sort()
    p90 = absr[int(0.9 * len(absr))]
    big = sum(1 for r in absr if r >= 0.005)  # moves >= 0.5%
    print(f"  {label:34s} n={len(rets):<4d} mean|r| {100*st.mean(absr):.3f}%  "
          f"median|r| {100*st.median(absr):.3f}%  p90 {100*p90:.3f}%  "
          f">=0.5%: {100*big/len(absr):.0f}%")


async def main() -> int:
    repo = SqlAlchemyRepository()
    try:
        signals = await repo.list_signals(limit=100_000)
        news = {}
        for s in signals:
            n = await repo.get_news_event(s.news_event_id)
            if n:
                news[s.id] = n
    finally:
        pass

    buckets: dict[str, list[float]] = {"all": [], "trump_any": [], "trump_market": [], "trump_own": []}
    directional: list[tuple[str, float]] = []  # (direction, raw 5m return)

    for s in signals:
        if s.instrument not in LIQUID:
            continue
        o = s.outcome or {}
        r5 = o.get("5m")
        if not isinstance(r5, (int, float)):
            continue
        n = news.get(s.id)
        title = (n.title if n else "") or ""
        buckets["all"].append(r5)
        if IS_TRUMP.search(title):
            buckets["trump_any"].append(r5)
            if MARKET_MOVING.search(title):
                buckets["trump_market"].append(r5)
                if s.direction != "neutral":
                    directional.append((s.direction, r5))
            if BY_TRUMP.search(title):
                buckets["trump_own"].append(r5)

    await dispose_engine()

    print("1) VOLATILITY — size of the 5m move (BTCUSDT/ETHUSDT only, direction ignored)\n")
    describe("every headline (baseline)", buckets["all"])
    describe("mentions Trump", buckets["trump_any"])
    describe("Trump + market-moving word", buckets["trump_market"])
    describe("posted by @realDonaldTrump", buckets["trump_own"])

    base = [abs(r) for r in buckets["all"]]
    tm = [abs(r) for r in buckets["trump_market"]]
    if len(tm) >= 5 and base:
        ratio = st.mean(tm) / st.mean(base)
        print(f"\n  -> Trump+market headlines move {ratio:.2f}x the average headline")
        if ratio < 1.15:
            print("     (no meaningful spike: the move is the same size as any other news)")

    print("\n2) DIRECTION — does the interpreter beat a coin flip on Trump+market news?\n")
    if len(directional) < 5:
        print("  too few directional signals")
        return 0
    signed = [(-r if d == "bearish" else r) for d, r in directional]
    hits = sum(1 for x in signed if x > 0)
    print(f"  n={len(signed)}  hit rate {100*hits/len(signed):.0f}%  "
          f"mean signed {100*st.mean(signed):+.3f}%")
    print(f"  mean |move| {100*st.mean([abs(x) for x in signed]):.3f}%")
    if abs(hits / len(signed) - 0.5) < 0.10:
        print("  -> direction is a coin flip. If the spike is real, trade the BREAKOUT,")
        print("     not the sign the model guessed.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
