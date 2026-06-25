"""Postgres + pgvector integration. Skipped unless RUN_DB_TESTS=1 with a live DB.

Run (with the compose Postgres up and migrated):
    RUN_DB_TESTS=1 DATABASE_URL=postgresql+asyncpg://market:market@localhost:5432/market \
        pytest tests/test_db_integration.py
"""

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_DB_TESTS") != "1",
    reason="set RUN_DB_TESTS=1 and provide a live, migrated Postgres",
)

from intelligence.contracts import (  # noqa: E402
    AnalogStats,
    BacktestReport,
    BacktestRun,
    EventEmbeddingRow,
    Metrics,
    NewsEvent,
    Signal,
)
from intelligence.embeddings import StubEmbedder  # noqa: E402

from backend.db.base import dispose_engine  # noqa: E402
from backend.db.repositories import SqlAlchemyRepository  # noqa: E402

EMB = StubEmbedder(1024)  # must match the vector(1024) column
_TAG = uuid4().hex[:8]  # unique per run so the test is re-runnable against a shared DB
INSTRUMENT = f"BTC{_TAG}"
ETH_INSTRUMENT = f"ETH{_TAG}"


async def test_signal_jsonb_and_pgvector_roundtrip():
    repo = SqlAlchemyRepository()
    now = datetime.now(timezone.utc)

    await repo.save_news_event(
        NewsEvent(id="n1", source="tree_news", received_at=now, title="bridge exploit")
    )

    sig = Signal(
        id=uuid4(),
        news_event_id="n1",
        instrument=INSTRUMENT,
        direction="bullish",
        confidence=0.7,
        event_type="exploit",
        state="PENDING_CONFIRMATION",
        created_at=now,
        updated_at=now,
        confirm_deadline=now + timedelta(seconds=180),
        analog=AnalogStats(k=5, sample_size=2, mean_return={"1h": 0.02}),
    )
    await repo.create_signal(sig)

    got = await repo.get_signal(sig.id)
    assert got is not None
    assert got.state == "PENDING_CONFIRMATION"
    assert got.analog.k == 5 and got.analog.mean_return["1h"] == 0.02
    assert got.confirm_deadline is not None

    await repo.update_signal(got.model_copy(update={"state": "TRADE_SIGNAL"}))
    assert (await repo.get_signal(sig.id)).state == "TRADE_SIGNAL"

    listed = await repo.list_signals(instrument=INSTRUMENT, state="TRADE_SIGNAL", limit=10)
    assert any(s.id == sig.id for s in listed)

    # pgvector cosine retrieval
    for i, r1h in enumerate([0.01, 0.05]):
        await repo.add_event_embedding(
            EventEmbeddingRow(
                id=uuid4(),
                news_event_id="n1",
                embedding=EMB.embed(f"exploit-{i}"),
                instrument=INSTRUMENT,
                event_type="exploit",
                fwd_return_5m=0.0,
                fwd_return_15m=0.0,
                fwd_return_1h=r1h,
                fwd_return_4h=0.0,
                occurred_at=now,
            )
        )
    rows = await repo.analog_returns(INSTRUMENT, "exploit", EMB.embed("query"), 5)
    assert len(rows) == 2
    assert all(len(r) == 4 for r in rows)

    # outcome selection picks an old, un-backfilled signal
    old = Signal(
        id=uuid4(),
        news_event_id="n1",
        instrument=ETH_INSTRUMENT,
        direction="bearish",
        confidence=0.7,
        event_type="depeg",
        state="EXPIRED",
        created_at=now - timedelta(hours=6),
        updated_at=now,
    )
    await repo.create_signal(old)
    due = await repo.signals_for_outcome(created_before=now - timedelta(hours=4), limit=50)
    assert any(s.id == old.id for s in due)

    await dispose_engine()


async def test_backtest_persist_roundtrip():
    repo = SqlAlchemyRepository()
    run_id = uuid4()
    overall = Metrics(
        sample_size=7, mean_return={"1h": 0.02}, hit_rate={"1h": 0.7}, confidence_return_corr=0.4
    )
    run = BacktestRun(
        id=run_id,
        created_at=datetime.now(timezone.utc),
        params={"strategy": "raw_bias", "counts": {"events": 10, "triggered": 7}},
        dataset_ref=f"synthetic:test-{run_id.hex[:6]}",
    )
    report = BacktestReport(run_id=run_id, by_event_type={"exploit": overall}, overall=overall)
    await repo.save_backtest(run, report)

    runs = await repo.list_backtest_runs()
    assert any(r.id == run_id for r in runs)

    got = await repo.get_backtest_report(run_id)
    assert got is not None
    assert got.overall.sample_size == 7
    assert got.by_event_type["exploit"].hit_rate["1h"] == 0.7

    await dispose_engine()
