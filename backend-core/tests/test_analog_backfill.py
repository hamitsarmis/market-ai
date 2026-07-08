"""Analog enrichment + outcome backfill, exercised fully in-memory (no DB)."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pandas as pd
import pytest

from intelligence.contracts import EventEmbeddingRow, NewsEvent, Signal
from intelligence.embeddings import StubEmbedder
from intelligence.prices import PriceSeries

from backend.analog import AnalogEnricher
from backend.db.repositories import InMemoryRepository
from backend.fsm.backfill import OutcomeBackfiller


def _emb(instrument="BTCUSDT", event_type="exploit", r1h=0.02, dim=8) -> EventEmbeddingRow:
    return EventEmbeddingRow(
        id=uuid4(),
        news_event_id="n",
        embedding=StubEmbedder(dim).embed(f"{instrument}{event_type}{r1h}"),
        instrument=instrument,
        event_type=event_type,
        fwd_return_5m=0.01,
        fwd_return_15m=0.015,
        fwd_return_1h=r1h,
        fwd_return_4h=0.03,
        occurred_at=datetime.now(timezone.utc),
    )


def _signal(instrument="BTCUSDT", event_type="exploit", state="ANALYZED") -> Signal:
    now = datetime.now(timezone.utc)
    return Signal(
        id=uuid4(),
        news_event_id="evt",
        instrument=instrument,
        direction="bullish",
        confidence=0.8,
        event_type=event_type,
        state=state,
        created_at=now,
        updated_at=now,
    )


async def test_analog_enricher_aggregates_matching_corpus():
    repo = InMemoryRepository()
    await repo.add_event_embedding(_emb(r1h=0.02))
    await repo.add_event_embedding(_emb(r1h=0.04))
    await repo.add_event_embedding(_emb(instrument="ETHUSDT", r1h=0.5))  # different instrument

    news = NewsEvent(
        id="evt", source="x", received_at=datetime.now(timezone.utc), title="bridge exploit drains funds"
    )
    stats = await AnalogEnricher(repo, StubEmbedder(8), k=5).enrich(_signal(), news)
    assert stats.sample_size == 2  # ETHUSDT excluded
    assert stats.mean_return["1h"] == pytest.approx(0.03)  # avg(0.02, 0.04)


async def test_analog_enricher_empty_corpus_returns_zero_sample():
    repo = InMemoryRepository()
    news = NewsEvent(id="e", source="x", received_at=datetime.now(timezone.utc), title="t")
    stats = await AnalogEnricher(repo, StubEmbedder(8)).enrich(_signal(), news)
    assert stats.sample_size == 0


def _uptrend_series(instrument, start, *, n=400, interval_s=60, base=100.0, step=0.05) -> PriceSeries:
    times = [
        int((pd.Timestamp(start) + pd.Timedelta(seconds=interval_s * i)).value // 1_000_000)
        for i in range(n)
    ]
    closes = [base + step * i for i in range(n)]
    frame = pd.DataFrame(
        {"open_time": times, "open": closes, "high": closes, "low": closes, "close": closes, "volume": [1.0] * n}
    )
    return PriceSeries.from_frame(frame, instrument, interval_s=interval_s)


class _FixedPriceFeed:
    def __init__(self, series):
        self.series = series

    async def recent_series(self, instrument, lookback_seconds, *, interval=None):
        return self.series


async def test_backfill_sets_outcome_and_grows_corpus():
    repo = InMemoryRepository()
    now = datetime.now(timezone.utc)
    t0 = now - timedelta(hours=6)  # past the 4h settle

    signal = _signal(state="TRADE_SIGNAL").model_copy(update={"created_at": t0, "updated_at": t0})
    await repo.create_signal(signal)
    await repo.save_news_event(
        NewsEvent(id="evt", source="x", received_at=t0, title="exploit hits protocol")
    )
    series = _uptrend_series("BTCUSDT", t0 - timedelta(minutes=10), n=420)

    backfiller = OutcomeBackfiller(
        repo, _FixedPriceFeed(series), StubEmbedder(8), settle_seconds=4 * 3600
    )
    processed = await backfiller.run_once()
    assert processed == 1

    updated = await repo.get_signal(signal.id)
    assert updated.outcome is not None
    assert updated.outcome["1h"] is not None and updated.outcome["1h"] > 0

    # the corpus grew, so analog retrieval now finds it
    rows = await repo.analog_returns("BTCUSDT", "exploit", StubEmbedder(8).embed("q"), 5)
    assert len(rows) == 1

    # already-backfilled signals are not reprocessed
    assert await backfiller.run_once() == 0


async def test_backfill_partial_fill_then_reselects():
    """A trade past 5m but before 4h gets a PARTIAL outcome (5m present, 4h absent),
    grows no corpus row yet, and stays re-selectable until 4h lands."""
    repo = InMemoryRepository()
    now = datetime.now(timezone.utc)
    t0 = now - timedelta(minutes=10)  # 5m has elapsed, 4h has not

    signal = _signal(state="TRADE_SIGNAL").model_copy(update={"created_at": t0, "updated_at": t0})
    await repo.create_signal(signal)
    await repo.save_news_event(NewsEvent(id="evt", source="x", received_at=t0, title="exploit"))
    # 25 one-minute bars from t0-10m → ends ~t0+15m: 5m computable, 1h/4h are not.
    series = _uptrend_series("BTCUSDT", t0 - timedelta(minutes=10), n=25)

    backfiller = OutcomeBackfiller(repo, _FixedPriceFeed(series), StubEmbedder(8))
    assert await backfiller.run_once() == 1

    updated = await repo.get_signal(signal.id)
    assert "5m" in updated.outcome and updated.outcome["5m"] is not None
    assert "4h" not in updated.outcome  # not yet elapsed → key omitted, not null
    # incomplete → no corpus row yet (analog needs the full record)
    assert len(await repo.analog_returns("BTCUSDT", "exploit", StubEmbedder(8).embed("q"), 5)) == 0
    # still incomplete → re-selected on the next cycle (not skipped)
    assert await backfiller.run_once() == 1


async def test_backfill_broadcasts_on_fill():
    """A filled outcome is broadcast so the dashboard updates without a reload."""
    repo = InMemoryRepository()
    now = datetime.now(timezone.utc)
    t0 = now - timedelta(minutes=10)
    signal = _signal(state="TRADE_SIGNAL").model_copy(update={"created_at": t0, "updated_at": t0})
    await repo.create_signal(signal)
    await repo.save_news_event(NewsEvent(id="evt", source="x", received_at=t0, title="exploit"))
    series = _uptrend_series("BTCUSDT", t0 - timedelta(minutes=10), n=25)

    sent: list = []

    async def broadcaster(msg):
        sent.append(msg)

    backfiller = OutcomeBackfiller(
        repo, _FixedPriceFeed(series), StubEmbedder(8), broadcaster=broadcaster
    )
    await backfiller.run_once()
    assert len(sent) == 1
    assert sent[0]["type"] == "signal.updated"
    assert sent[0]["signal"]["outcome"]["5m"] is not None
