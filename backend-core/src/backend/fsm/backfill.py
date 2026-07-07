"""Outcome backfill: realized forward returns + corpus growth.

Once a signal's 4h horizon has elapsed, compute its realized forward returns from
price and write them to ``signals.outcome``; also insert an ``event_embeddings`` row
so future analog retrieval learns from it (CONTRACT §10 — the live corpus and the
backtest seed share the same table). Reuses the SAME forward-return code as the
backtest.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

from intelligence.contracts import HORIZON_SECONDS, RETURN_HORIZONS
from intelligence.contracts import EventEmbeddingRow as EmbeddingRecord
from intelligence.embeddings import Embedder, get_embedder
from intelligence.enrichment import analog_text
from intelligence.returns import forward_returns

from ..adapters.price import PriceFeed
from ..db.repositories import Repository

logger = logging.getLogger("backend.backfill")

_SETTLE_DEFAULT = HORIZON_SECONDS["4h"] + 300  # 4h + a small buffer


def _is_permanent_price_error(exc: Exception) -> bool:
    """True for a client (4xx) error from the price feed — e.g. Binance 400 for a
    delisted/unknown symbol. These never succeed on retry, so we mark the signal
    instead of re-selecting (and re-logging) it every cycle."""
    import httpx

    resp = getattr(exc, "response", None)
    return (
        isinstance(exc, httpx.HTTPStatusError)
        and resp is not None
        and 400 <= resp.status_code < 500
    )


class OutcomeBackfiller:
    def __init__(
        self,
        repo: Repository,
        price_feed: PriceFeed,
        embedder: Optional[Embedder] = None,
        *,
        settle_seconds: Optional[int] = None,
        interval: float = 300.0,
        batch: int = 50,
    ) -> None:
        self.repo = repo
        self.price_feed = price_feed
        self.embedder = embedder or get_embedder("stub")
        self.settle_seconds = settle_seconds if settle_seconds is not None else _SETTLE_DEFAULT
        self.interval = interval
        self.batch = batch

    async def run_once(self) -> int:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=self.settle_seconds)
        signals = await self.repo.signals_for_outcome(created_before=cutoff, limit=self.batch)
        done = 0
        skipped = 0
        for signal in signals:
            try:
                await self._backfill_one(signal, now)
                done += 1
            except Exception as exc:
                if _is_permanent_price_error(exc):
                    # delisted/unknown symbol: mark so it leaves the queue for good
                    await self._mark_no_price(signal, now)
                    skipped += 1
                    logger.debug(
                        "backfill skipped %s (%s): no price data", signal.id, signal.instrument
                    )
                else:
                    logger.warning("backfill failed for %s: %s", signal.id, exc)
        if done or skipped:
            logger.info("backfilled %d outcomes, marked %d with no price data", done, skipped)
        return done

    async def _mark_no_price(self, signal, now: datetime) -> None:
        """Write a non-null sentinel outcome so ``signals_for_outcome`` (outcome IS
        NULL) never re-selects this signal — its symbol has no price history."""
        await self.repo.update_signal(
            signal.model_copy(
                update={
                    "outcome": {"error": "no_price_data", "instrument": signal.instrument},
                    "updated_at": now,
                }
            )
        )

    async def _backfill_one(self, signal, now: datetime) -> None:
        t0 = signal.created_at
        lookback = int((now - t0).total_seconds()) + HORIZON_SECONDS["4h"] + 120
        series = await self.price_feed.recent_series(signal.instrument, lookback)
        raw = forward_returns(series, t0)

        await self.repo.update_signal(
            signal.model_copy(update={"outcome": dict(raw), "updated_at": now})
        )

        news = await self.repo.get_news_event(signal.news_event_id)
        summary = (
            " ".join(p for p in (news.title, news.body) if p) if news is not None else ""
        )
        vec = await asyncio.to_thread(
            self.embedder.embed, analog_text(signal.instrument, signal.event_type, summary)
        )
        await self.repo.add_event_embedding(
            EmbeddingRecord(
                id=uuid4(),
                news_event_id=signal.news_event_id,
                embedding=vec,
                instrument=signal.instrument,
                event_type=signal.event_type,
                fwd_return_5m=raw["5m"],
                fwd_return_15m=raw["15m"],
                fwd_return_1h=raw["1h"],
                fwd_return_4h=raw["4h"],
                occurred_at=t0,
            )
        )

    async def run(self) -> None:
        logger.info("outcome backfill loop starting (settle=%ss)", self.settle_seconds)
        while True:
            try:
                await self.run_once()
            except Exception:
                logger.exception("backfill loop error")
            await asyncio.sleep(self.interval)
