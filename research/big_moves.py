"""Does the news feed produce ~1 big, catchable move per month on a liquid pair?

The ask: one spike a month, high hit rate, ~3%. That is a rare-event strategy, not the
43-trades-of-0.1% grind we have been measuring. It is a different question and deserves
its own answer.

So: over everything the pipeline has seen, on BTCUSDT/ETHUSDT only (where size can go),
how often does the price move >=1% / >=2% / >=3% in the hour AFTER a headline prints?
The returns are the backfilled, news-anchored ones — exactly the window a system reading
that headline could have traded.

Reports the rate per month, which categories produce them, and lists the actual events so
we can see whether they are recognisable in advance or only in hindsight.

    docker compose exec backend python /path/to/big_moves.py
"""

from __future__ import annotations

import asyncio
import sys
from collections import defaultdict
from datetime import timezone

from backend.db.base import dispose_engine
from backend.db.repositories import SqlAlchemyRepository

LIQUID = {"BTCUSDT", "ETHUSDT"}
HORIZONS = ("5m", "15m", "1h")
BUCKETS = (0.005, 0.010, 0.020, 0.030)


def aware(d):
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


async def main() -> int:
    repo = SqlAlchemyRepository()
    try:
        signals = await repo.list_signals(limit=100_000)
        rows = []
        for s in signals:
            if s.instrument not in LIQUID:
                continue
            o = s.outcome or {}
            moves = [o[h] for h in HORIZONS if isinstance(o.get(h), (int, float))]
            if not moves:
                continue
            peak = max(moves, key=abs)          # biggest absolute excursion within the hour
            n = await repo.get_news_event(s.news_event_id)
            rows.append({
                "t": aware(s.created_at), "inst": s.instrument, "peak": peak,
                "event": s.event_type, "conf": s.confidence, "dir": s.direction,
                "title": ((n.title if n else "") or "")[:60],
            })
    finally:
        await dispose_engine()

    if not rows:
        print("no data")
        return 1
    span_days = (max(r["t"] for r in rows) - min(r["t"] for r in rows)).total_seconds() / 86400
    months = max(span_days / 30.0, 0.01)
    print(f"{len(rows)} headline-anchored windows on BTC/ETH over {span_days:.0f} days "
          f"({months:.2f} months)\n")

    print("HOW OFTEN DOES THE PRICE MOVE, IN THE HOUR AFTER A HEADLINE?")
    print(f"  {'threshold':>10s} {'events':>7s} {'per month':>10s}")
    for b in BUCKETS:
        hits = [r for r in rows if abs(r["peak"]) >= b]
        print(f"  {'>= '+str(round(100*b,1))+'%':>10s} {len(hits):>7d} {len(hits)/months:>10.1f}")

    big = sorted([r for r in rows if abs(r["peak"]) >= 0.010], key=lambda r: -abs(r["peak"]))
    print(f"\nWHICH CATEGORIES PRODUCE THE >=1% MOVES?  (n={len(big)})")
    per = defaultdict(int)
    for r in big:
        per[r["event"]] += 1
    for k, v in sorted(per.items(), key=lambda kv: -kv[1]):
        print(f"  {k:14s} {v}")

    print(f"\nTHE ACTUAL >=1% EVENTS (could a rule have known in advance?)")
    print(f"  {'move':>7s} {'dir':>8s} {'conf':>5s} {'category':14s} headline")
    for r in big[:15]:
        flag = "OK " if (r["dir"] != "neutral" and (r["peak"] > 0) == (r["dir"] == "bullish")) else "MISS"
        print(f"  {100*r['peak']:>+6.2f}% {r['dir']:>8s} {r['conf']:>5.2f} {r['event']:14s} {r['title']}")
        print(f"          direction call: {flag}")

    # Would trading only these have worked? direction accuracy on big moves
    directional = [r for r in big if r["dir"] != "neutral"]
    if directional:
        hit = sum(1 for r in directional if (r["peak"] > 0) == (r["dir"] == "bullish"))
        print(f"\nDIRECTION ON THE BIG MOVES: {hit}/{len(directional)} correct "
              f"({100*hit/len(directional):.0f}%)")
        print("  (a coin flip is 50%. To make 3%/month on one trade, you need to be right")
        print("   AND the move must be >=3%.)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
