"""Live analog enrichment — the async counterpart of intelligence.enrichment.

Embeds the news summary + event_type + instrument, retrieves the k nearest past
events from the corpus (via the repository's pgvector cosine query), and aggregates
their forward returns with the shared ``intelligence.enrichment.aggregate_analogs``.
Always returns AnalogStats (sample_size may be 0 — never hidden, per CONTRACT §3).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from intelligence.contracts import AnalogStats, NewsEvent, Signal
from intelligence.embeddings import Embedder, get_embedder
from intelligence.enrichment import aggregate_analogs, analog_text

from .db.repositories import Repository

logger = logging.getLogger("backend.analog")


class AnalogEnricher:
    def __init__(self, repo: Repository, embedder: Optional[Embedder] = None, *, k: int = 5) -> None:
        self.repo = repo
        self.embedder = embedder or get_embedder("stub")
        self.k = k

    async def enrich(self, signal: Signal, news: NewsEvent) -> AnalogStats:
        summary = " ".join(p for p in (news.title, news.body) if p)
        text = analog_text(signal.instrument, signal.event_type, summary)
        vec = await asyncio.to_thread(self.embedder.embed, text)
        rows = await self.repo.analog_returns(signal.instrument, signal.event_type, vec, self.k)
        return aggregate_analogs(rows, self.k)


def make_analog_enricher(settings, repo: Repository) -> AnalogEnricher:
    embedder = get_embedder(settings.embedding_backend, dim=settings.embedding_dim)
    return AnalogEnricher(repo, embedder)
