"""Re-run the FSM over signals stranded in ``NEW`` (interpreter outage recovery).

When the interpreter is down (e.g. the Claude Code token goes stale → ``claude -p``
returns 401), ``handle_news`` still writes the ``NEW`` placeholder row but the
interpret step throws and ``_safe_handle`` swallows it — leaving an orphan stuck at
``NEW`` with ``neutral / 0 / other``. This backfills those: interpret each one now,
then advance it exactly like the live pipeline would have, using **historical**
Binance klines for confirmation (the live window is long past). The existing
outcome backfiller then fills ``signals.outcome`` so the run is usable by
``python -m backend.backtest --from-db``.

Cost note: each item is one real interpreter call (Max quota). Run a small
``--limit`` first to gauge the spend, then the rest.

    docker compose exec backend python -m backend.reprocess_orphans --limit 25
    docker compose exec backend python -m backend.reprocess_orphans          # all NEW
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import pandas as pd

from intelligence.config import PolicyConfig, load_policy
from intelligence.confirmation import passes_trigger, simulate_confirmation
from intelligence.contracts import ConfirmationResult, NewsEvent, Signal
from intelligence.datafeeds.binance import INTERVAL_MS, fetch_klines
from intelligence.prices import PriceSeries

from .db.base import dispose_engine
from .db.repositories import SqlAlchemyRepository
from .live import build_interpret_fn
from .settings import get_settings

logger = logging.getLogger("backend.reprocess")

_KLINE_COLS = ["instrument", "open_time", "open", "high", "low", "close", "volume"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event_time(news: Optional[NewsEvent], signal: Signal) -> datetime:
    """The news moment — same t0 handle_news uses (published_at or received_at),
    falling back to the orphan's created_at when the news row is gone."""
    if news is not None:
        return news.published_at or news.received_at
    return signal.created_at


async def _confirmation_series(
    instrument: str, t0: datetime, policy: PolicyConfig, base_url: str, interval: str = "1m"
) -> PriceSeries:
    """Historical kline window around t0 covering the pre-news reference range and
    the confirmation window — so simulate_confirmation runs the exact backtest path."""
    interval_s = INTERVAL_MS[interval] // 1000
    pre = policy.pre_news_lookback_seconds + interval_s
    post = policy.window_seconds + interval_s
    start_ms = int((t0.timestamp() - pre) * 1000)
    end_ms = int((t0.timestamp() + post) * 1000)
    rows = await asyncio.to_thread(
        fetch_klines, instrument, interval, start_ms, end_ms, base_url=base_url, pause=0.0
    )
    frame = pd.DataFrame(rows, columns=_KLINE_COLS)
    return PriceSeries.from_frame(frame, instrument, interval_s=interval_s)


async def reprocess_one(repo, settings, policy, interpret_fn, signal: Signal) -> str:
    """Interpret one orphan and advance it. Returns a short outcome tag for the tally."""
    news = await repo.get_news_event(signal.news_event_id)
    if news is None:
        # No news row to interpret from — retire the orphan so it stops lingering.
        await repo.update_signal(
            signal.model_copy(update={"state": "EXPIRED", "updated_at": _now()})
        )
        return "no_news"

    interp = await asyncio.to_thread(interpret_fn, news)
    t0 = _event_time(news, signal)
    updated = signal.model_copy(
        update=dict(
            instrument=interp.instrument,
            direction=interp.direction,
            confidence=interp.confidence,
            event_type=interp.event_type,
            updated_at=_now(),
        )
    )

    if not passes_trigger(interp.direction, interp.confidence, interp.event_type, policy):
        await repo.update_signal(updated.model_copy(update={"state": "EXPIRED"}))
        return "expired_untriggered"

    deadline = t0 + timedelta(seconds=policy.window_seconds)
    updated = updated.model_copy(update={"confirm_deadline": deadline})
    try:
        series = await _confirmation_series(
            interp.instrument, t0, policy, settings.binance_base_url
        )
        outcome = simulate_confirmation(series, t0, interp.direction, policy)
    except Exception as exc:
        logger.warning("confirmation sim failed for %s (%s): %s", signal.id, interp.instrument, exc)
        outcome = None

    if outcome is not None and outcome.confirmed:
        result = ConfirmationResult(
            confirmed=True,
            confirmed_at=outcome.confirmed_at,
            trigger=outcome.trigger,
            price_at_signal=outcome.price_at_signal,
            price_at_confirm=outcome.price_at_confirm,
        )
        await repo.update_signal(
            updated.model_copy(update={"state": "TRADE_SIGNAL", "confirmation": result})
        )
        return "trade_signal"

    result = (
        ConfirmationResult(confirmed=False, price_at_signal=outcome.price_at_signal)
        if outcome is not None
        else None
    )
    await repo.update_signal(
        updated.model_copy(update={"state": "EXPIRED", "confirmation": result})
    )
    return "expired_unconfirmed"


async def _run(limit: Optional[int]) -> dict:
    settings = get_settings()
    policy = load_policy(settings.policy_path)
    interpret_fn = build_interpret_fn(settings)
    repo = SqlAlchemyRepository()
    tally: dict[str, int] = {}
    try:
        # Oldest-first so a partial run clears the backlog chronologically.
        orphans = await repo.list_signals(state="NEW", limit=limit or 10_000_000)
        orphans = sorted(orphans, key=lambda s: s.created_at)
        if limit is not None:
            orphans = orphans[:limit]
        total = len(orphans)
        logger.info("reprocessing %d NEW orphans (interpreter=%s)", total, settings.interpreter)
        for i, signal in enumerate(orphans, 1):
            try:
                tag = await reprocess_one(repo, settings, policy, interpret_fn, signal)
            except Exception as exc:
                logger.warning("reprocess failed for %s: %s", signal.id, exc)
                tag = "error"
            tally[tag] = tally.get(tag, 0) + 1
            if i % 10 == 0 or i == total:
                logger.info("  %d/%d done — %s", i, total, dict(sorted(tally.items())))
    finally:
        await dispose_engine()
    return tally


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(
        prog="python -m backend.reprocess_orphans",
        description="Interpret + advance signals stranded in NEW (interpreter-outage recovery).",
    )
    parser.add_argument(
        "--limit", type=int, help="only the oldest N orphans (omit = all NEW). Start small."
    )
    args = parser.parse_args(argv)

    tally = asyncio.run(_run(args.limit))
    print("\nreprocess summary:")
    for tag, n in sorted(tally.items()):
        print(f"  {tag:22s} {n}")
    print("\n↳ run the outcome backfill next so these become backtest-usable:")
    print("  the live backfill loop fills them automatically, or trigger it once.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
