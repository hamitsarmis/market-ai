"""Are we LATE to the Trump spike, rather than there being no spike?

`trump_spike.py` found Trump headlines move 0.83x an average headline in the 5 minutes
AFTER the headline prints. That reads as "Trump doesn't move crypto", which contradicts
what anyone watching a tariff post can see.

The alternative explanation: the market moves when Trump SPEAKS; the newswire prints
minutes later; we timestamp from the print. So we would be measuring the aftermath, not
the event.

That is testable. Compare, for the same headlines:
    BEFORE:  |return| over the 5 minutes ENDING at the headline timestamp
    AFTER :  |return| over the 5 minutes STARTING at the headline timestamp

If BEFORE >> AFTER, the spike is real and we arrive after it. That is a latency problem
(fix the source), not an alpha problem. If BEFORE ~ AFTER ~ baseline, there is simply no
Trump spike in crypto and the idea is dead.

    docker compose exec backend python /path/to/trump_late.py
"""

from __future__ import annotations

import asyncio
import re
import statistics as st
import sys
from datetime import timedelta, timezone

import httpx

from backend.db.base import dispose_engine
from backend.db.repositories import SqlAlchemyRepository
from backend.settings import get_settings

LIQUID = {"BTCUSDT", "ETHUSDT"}
IS_TRUMP = re.compile(r"\btrump\b", re.I)
MARKET_MOVING = re.compile(
    r"\b(tariff|tariffs|ceasefire|cease-fire|war|iran|china|fed|powell|rate|rates|"
    r"sanction|sanctions|ban|reserve|regulat|executive order|crypto|bitcoin|nuclear)\b",
    re.I,
)


def aware(d):
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


async def window(c, base, symbol, start, minutes) -> float | None:
    """|close-to-close return| over `minutes` starting at `start`."""
    ms = int(start.timestamp() * 1000)
    r = await c.get(f"{base}/api/v3/klines", params={
        "symbol": symbol, "interval": "1m", "startTime": ms,
        "endTime": ms + (minutes + 1) * 60_000, "limit": minutes + 2})
    kl = r.json()
    if not isinstance(kl, list) or len(kl) < minutes:
        return None
    o = float(kl[0][1])
    cl = float(kl[min(minutes, len(kl)) - 1][4])
    return abs((cl - o) / o) if o else None


async def main() -> int:
    settings = get_settings()
    repo = SqlAlchemyRepository()
    try:
        signals = await repo.list_signals(limit=100_000)
        picks = []
        for s in signals:
            if s.instrument not in LIQUID:
                continue
            n = await repo.get_news_event(s.news_event_id)
            if not n:
                continue
            t = (n.title or "")
            if IS_TRUMP.search(t) and MARKET_MOVING.search(t):
                picks.append((aware(n.published_at or n.received_at), s.instrument, t[:56]))
    finally:
        await dispose_engine()

    picks.sort()
    picks = picks[:180]  # cap the fetches
    print(f"{len(picks)} Trump + market-moving headlines on BTC/ETH\n")

    before, after = [], []
    async with httpx.AsyncClient(timeout=20) as c:
        for t0, sym, _title in picks:
            b = await window(c, settings.binance_base_url, sym, t0 - timedelta(minutes=5), 5)
            a = await window(c, settings.binance_base_url, sym, t0, 5)
            if b is not None and a is not None:
                before.append(b)
                after.append(a)

    if len(before) < 10:
        print("too few windows fetched")
        return 1

    print(f"n={len(before)} headlines with both windows\n")
    print(f"  |move| in the 5m BEFORE the headline : mean {100*st.mean(before):.3f}%  "
          f"median {100*st.median(before):.3f}%")
    print(f"  |move| in the 5m AFTER  the headline : mean {100*st.mean(after):.3f}%  "
          f"median {100*st.median(after):.3f}%")
    ratio = st.mean(before) / st.mean(after) if st.mean(after) else 0
    print(f"\n  before/after = {ratio:.2f}x")
    bigger = sum(1 for b, a in zip(before, after) if b > a)
    print(f"  the move was already larger BEFORE the print in {bigger}/{len(before)} "
          f"({100*bigger/len(before):.0f}%) of cases")

    print()
    if ratio > 1.3:
        print("  -> WE ARE LATE. The spike happens before the wire prints. This is a")
        print("     latency problem: the fix is a faster source (Truth Social / X firehose),")
        print("     not a better model. An LLM in the loop cannot recover a move already made.")
    elif ratio < 0.8:
        print("  -> The move happens AFTER the print: there is something to trade, and our")
        print("     pipeline is not structurally too late.")
    else:
        print("  -> Before ~ after. No distinct spike around Trump headlines in crypto;")
        print("     the move is ordinary news noise in both directions.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
