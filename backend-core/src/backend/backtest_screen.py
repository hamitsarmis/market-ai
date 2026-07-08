"""News-anchored screening: event_type x confidence-threshold grid, NO confirmation.

The confirmation step costs ~10 points of alpha (entry lag: news-anchored +8.95% vs
confirmation-anchored -1.86% on the 5m horizon). This measures the alternative the
user proposed — enter at NEWS time (the anchor of the stored `outcome`), skip the
confirmation wait, then screen by category and confidence threshold — to find which
slice is profitable net of FUTURES fees.

Read-only: reuses interpretations + backfilled outcomes already in Postgres. Zero
LLM calls, zero price fetches.

    docker compose exec backend python -m backend.backtest_screen
    docker compose exec backend python -m backend.backtest_screen --horizon 15m --fee 0.001

Caveat: "news time" is idealized. The live interpreter still takes ~10-17s, so real
entry is news+~15s — better than confirmation's +30-150s, but not zero. Treat these
as an optimistic upper bound on the no-confirmation strategy.
"""

from __future__ import annotations

import argparse
import asyncio

from .db.base import dispose_engine
from .db.repositories import SqlAlchemyRepository

CONF_THRESHOLDS = [0.0, 0.5, 0.6, 0.7, 0.8]
DEFAULT_FEE = 0.001  # 0.10% round-trip — USDT-M futures taker (0.05% each way)


def _dir_adjust(direction: str, raw: float) -> float:
    return -raw if direction == "bearish" else raw


def _cell(rows: list[tuple[float, float]], fee: float) -> dict:
    """rows: list of (confidence, dir_adjusted_return). Returns n/mean/hit/net."""
    if not rows:
        return {"n": 0, "mean": 0.0, "hit": 0.0, "net": 0.0}
    rets = [r for _, r in rows]
    wins = sum(1 for r in rets if r > 0)
    gross = sum(rets)
    return {
        "n": len(rets),
        "mean": gross / len(rets),
        "hit": wins / len(rets),
        "net": gross - len(rets) * fee,
    }


async def _load(horizon: str) -> dict[str, list[tuple[float, float]]]:
    """category -> list of (confidence, direction-adjusted news-anchored return)."""
    repo = SqlAlchemyRepository()
    by_cat: dict[str, list[tuple[float, float]]] = {}
    try:
        signals = await repo.list_signals(limit=10_000_000)
        for s in signals:
            if s.direction == "neutral":
                continue  # not a tradable bias
            o = s.outcome or {}
            r = o.get(horizon)
            if not isinstance(r, (int, float)):
                continue
            by_cat.setdefault(s.event_type, []).append(
                (s.confidence, _dir_adjust(s.direction, r))
            )
    finally:
        await dispose_engine()
    return by_cat


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m backend.backtest_screen")
    p.add_argument("--horizon", default="5m", choices=["5m", "15m", "1h", "4h"])
    p.add_argument("--fee", type=float, default=DEFAULT_FEE, help="round-trip fee fraction")
    args = p.parse_args(argv)

    by_cat = asyncio.run(_load(args.horizon))
    if not by_cat:
        print("no signals with outcomes found.")
        return 1

    print(
        f"News-anchored screening — {args.horizon} horizon, "
        f"fee {args.fee*100:.2f}% round-trip (futures), NO confirmation\n"
    )
    header = "  ".join(f"conf≥{t:.1f}".rjust(16) for t in CONF_THRESHOLDS)
    print(f"{'category':13s} {header}")
    print("-" * (13 + len(header) + 4))

    # net% per cell; n in parens. Also an ALL row.
    all_rows = [row for rows in by_cat.values() for row in rows]
    for cat in sorted(by_cat, key=lambda c: -len(by_cat[c])):
        rows = by_cat[cat]
        cells = []
        for t in CONF_THRESHOLDS:
            c = _cell([r for r in rows if r[0] >= t], args.fee)
            cells.append(f"{100*c['net']:+.2f}% (n={c['n']})".rjust(16))
        print(f"{cat:13s} " + "  ".join(cells))

    cells = []
    for t in CONF_THRESHOLDS:
        c = _cell([r for r in all_rows if r[0] >= t], args.fee)
        cells.append(f"{100*c['net']:+.2f}% (n={c['n']})".rjust(16))
    print(f"{'ALL':13s} " + "  ".join(cells))

    print("\n(each cell = net total P&L after fees, direction-adjusted, news-anchored)")
    print("(positive = the category/threshold slice was profitable entering at news time)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
