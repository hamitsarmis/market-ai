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
        for signal in signals:
            try:
                await self._backfill_one(signal, now)
                done += 1
            except Exception as exc:
                logger.warning("backfill failed for %s: %s", signal.id, exc)
        if done:
            logger.info("backfilled %d signal outcomes", done)
        return done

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
