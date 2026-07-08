"""Repository: the persistence boundary the API and FSM depend on.

A ``Repository`` Protocol with two implementations:

* :class:`InMemoryRepository` — for unit tests and ingestion-off runs (no DB). It
  even does a brute-force cosine for analog retrieval so the analog/backfill paths
  are testable without Postgres.
* :class:`SqlAlchemyRepository` — Postgres-backed, hydrating ORM rows ⇄ Pydantic,
  using pgvector cosine distance for analog retrieval.

Nested objects round-trip through JSONB via ``model_dump(mode="json")`` so datetimes
become ISO strings on the way in and Pydantic re-parses them on the way out.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol, runtime_checkable
from uuid import UUID

import numpy as np
from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from intelligence.contracts import (
    AnalogStats,
    BacktestReport,
    BacktestRun,
    ConfirmationResult,
    EventEmbeddingRow as EmbeddingRecord,
    Metrics,
    NewsEvent,
    Signal,
)

from .base import get_sessionmaker
from .models import (
    BacktestReportRow,
    BacktestRunRow,
    EventEmbeddingRow as EventEmbeddingTable,
    NewsEventRow,
    SignalRow,
)

# An analog row aligned to RETURN_HORIZONS order: (5m, 15m, 1h, 4h).
AnalogRow = tuple[Optional[float], Optional[float], Optional[float], Optional[float]]
_OUTCOME_STATES = ("TRADE_SIGNAL", "EXPIRED")


def _outcome_incomplete(outcome) -> bool:
    """A signal still needs (more) backfill unless its 4h return has landed or it
    was permanently marked with no price data. Lets a row be re-selected each cycle
    so its outcome grows 5m → 15m → 1h → 4h (partial-fill backfill)."""
    if outcome is None:
        return True
    return "4h" not in outcome and "error" not in outcome


@runtime_checkable
class Repository(Protocol):
    async def save_news_event(self, news: NewsEvent) -> None: ...
    async def get_news_event(self, news_event_id: str) -> Optional[NewsEvent]: ...
    async def create_signal(self, signal: Signal) -> Signal: ...
    async def update_signal(self, signal: Signal) -> Signal: ...
    async def get_signal(self, signal_id: UUID) -> Optional[Signal]: ...
    async def list_signals(
        self, *, state=None, event_type=None, instrument=None, limit: int = 100
    ) -> list[Signal]: ...
    async def signals_for_outcome(
        self, *, created_before: datetime, limit: int = 100
    ) -> list[Signal]: ...
    async def add_event_embedding(self, record: EmbeddingRecord) -> None: ...
    async def analog_returns(
        self, instrument: str, event_type: str, embedding: list[float], k: int
    ) -> list[AnalogRow]: ...
    async def save_backtest(self, run: BacktestRun, report: BacktestReport) -> None: ...
    async def list_backtest_runs(self) -> list[BacktestRun]: ...
    async def get_backtest_report(self, run_id: UUID) -> Optional[BacktestReport]: ...


# --- converters -------------------------------------------------------------
def _signal_values(sig: Signal) -> dict:
    return dict(
        id=sig.id,
        news_event_id=sig.news_event_id,
        instrument=sig.instrument,
        direction=sig.direction,
        confidence=sig.confidence,
        event_type=sig.event_type,
        state=sig.state,
        analog=sig.analog.model_dump(mode="json") if sig.analog else None,
        created_at=sig.created_at,
        updated_at=sig.updated_at,
        confirm_deadline=sig.confirm_deadline,
        confirmation=sig.confirmation.model_dump(mode="json") if sig.confirmation else None,
        outcome=sig.outcome,
    )


def _to_signal(row: SignalRow, *, title: str = "", url: Optional[str] = None) -> Signal:
    return Signal(
        id=row.id,
        news_event_id=row.news_event_id,
        title=title or "",
        url=url,
        instrument=row.instrument,
        direction=row.direction,
        confidence=row.confidence,
        event_type=row.event_type,
        state=row.state,
        analog=AnalogStats(**row.analog) if row.analog else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
        confirm_deadline=row.confirm_deadline,
        confirmation=ConfirmationResult(**row.confirmation) if row.confirmation else None,
        outcome=row.outcome,
    )


def _to_news(row: NewsEventRow) -> NewsEvent:
    return NewsEvent(
        id=row.id,
        source=row.source,
        received_at=row.received_at,
        published_at=row.published_at,
        title=row.title,
        body=row.body,
        symbols=row.symbols or [],
        url=row.url,
        raw=row.raw or {},
    )


def _embedding_returns(record: EmbeddingRecord) -> AnalogRow:
    return (record.fwd_return_5m, record.fwd_return_15m, record.fwd_return_1h, record.fwd_return_4h)


# --- in-memory --------------------------------------------------------------
class InMemoryRepository:
    def __init__(self) -> None:
        self._signals: dict[UUID, Signal] = {}
        self._news: dict[str, NewsEvent] = {}
        self._embeddings: list[EmbeddingRecord] = []
        self._runs: dict[UUID, BacktestRun] = {}
        self._reports: dict[UUID, BacktestReport] = {}

    async def save_news_event(self, news: NewsEvent) -> None:
        self._news[news.id] = news.model_copy(deep=True)

    async def get_news_event(self, news_event_id: str) -> Optional[NewsEvent]:
        found = self._news.get(news_event_id)
        return found.model_copy(deep=True) if found else None

    async def create_signal(self, signal: Signal) -> Signal:
        self._signals[signal.id] = signal.model_copy(deep=True)
        return signal

    async def update_signal(self, signal: Signal) -> Signal:
        self._signals[signal.id] = signal.model_copy(deep=True)
        return signal

    async def get_signal(self, signal_id: UUID) -> Optional[Signal]:
        found = self._signals.get(signal_id)
        return found.model_copy(deep=True) if found else None

    async def list_signals(self, *, state=None, event_type=None, instrument=None, limit=100):
        items = sorted(self._signals.values(), key=lambda s: s.created_at, reverse=True)
        out = [
            s
            for s in items
            if (state is None or s.state == state)
            and (event_type is None or s.event_type == event_type)
            and (instrument is None or s.instrument == instrument)
        ]
        return [s.model_copy(deep=True) for s in out[:limit]]

    async def signals_for_outcome(self, *, created_before: datetime, limit: int = 100):
        out = [
            s
            for s in self._signals.values()
            if s.state in _OUTCOME_STATES
            and _outcome_incomplete(s.outcome)
            and s.created_at < created_before
        ]
        out.sort(key=lambda s: s.created_at)
        return [s.model_copy(deep=True) for s in out[:limit]]

    async def add_event_embedding(self, record: EmbeddingRecord) -> None:
        self._embeddings.append(record.model_copy(deep=True))

    async def analog_returns(self, instrument, event_type, embedding, k):
        query = np.asarray(embedding, dtype=float)
        qnorm = float(np.linalg.norm(query)) or 1.0
        scored = []
        for rec in self._embeddings:
            if rec.instrument != instrument or rec.event_type != event_type:
                continue
            vec = np.asarray(rec.embedding, dtype=float)
            vnorm = float(np.linalg.norm(vec)) or 1.0
            scored.append((float(query @ vec) / (qnorm * vnorm), rec))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [_embedding_returns(rec) for _, rec in scored[:k]]

    async def save_backtest(self, run: BacktestRun, report: BacktestReport) -> None:
        self._runs[run.id] = run.model_copy(deep=True)
        self._reports[report.run_id] = report.model_copy(deep=True)

    async def list_backtest_runs(self) -> list[BacktestRun]:
        runs = sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)
        return [r.model_copy(deep=True) for r in runs]

    async def get_backtest_report(self, run_id: UUID) -> Optional[BacktestReport]:
        rep = self._reports.get(run_id)
        return rep.model_copy(deep=True) if rep else None


# --- SQLAlchemy -------------------------------------------------------------
class SqlAlchemyRepository:
    def __init__(self, sessionmaker: Optional[async_sessionmaker] = None) -> None:
        self._sm = sessionmaker or get_sessionmaker()

    async def save_news_event(self, news: NewsEvent) -> None:
        async with self._sm() as session:
            row = await session.get(NewsEventRow, news.id)
            # python mode: keep datetimes as datetime (TIMESTAMPTZ) and symbols/raw
            # as list/dict (JSONB). mode="json" would stringify the datetimes.
            values = news.model_dump()
            if row is None:
                session.add(NewsEventRow(**values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            await session.commit()

    async def get_news_event(self, news_event_id: str) -> Optional[NewsEvent]:
        async with self._sm() as session:
            row = await session.get(NewsEventRow, news_event_id)
            return _to_news(row) if row else None

    async def create_signal(self, signal: Signal) -> Signal:
        async with self._sm() as session:
            session.add(SignalRow(**_signal_values(signal)))
            await session.commit()
        return signal

    async def update_signal(self, signal: Signal) -> Signal:
        async with self._sm() as session:
            row = await session.get(SignalRow, signal.id)
            if row is None:
                session.add(SignalRow(**_signal_values(signal)))
            else:
                for key, value in _signal_values(signal).items():
                    setattr(row, key, value)
            await session.commit()
        return signal

    async def get_signal(self, signal_id: UUID) -> Optional[Signal]:
        async with self._sm() as session:
            row = await session.get(SignalRow, signal_id)
            if row is None:
                return None
            news = await session.get(NewsEventRow, row.news_event_id)
            return _to_signal(
                row,
                title=news.title if news else "",
                url=news.url if news else None,
            )

    async def list_signals(self, *, state=None, event_type=None, instrument=None, limit=100):
        # LEFT JOIN news_events so each signal carries its headline + source url for
        # the dashboard card (denormalized on read; not stored on the signal row).
        stmt = select(SignalRow, NewsEventRow.title, NewsEventRow.url).outerjoin(
            NewsEventRow, SignalRow.news_event_id == NewsEventRow.id
        )
        if state is not None:
            stmt = stmt.where(SignalRow.state == state)
        if event_type is not None:
            stmt = stmt.where(SignalRow.event_type == event_type)
        if instrument is not None:
            stmt = stmt.where(SignalRow.instrument == instrument)
        stmt = stmt.order_by(SignalRow.created_at.desc()).limit(limit)
        async with self._sm() as session:
            rows = (await session.execute(stmt)).all()
        return [_to_signal(sig, title=title or "", url=url) for (sig, title, url) in rows]

    async def signals_for_outcome(self, *, created_before: datetime, limit: int = 100):
        stmt = (
            select(SignalRow)
            .where(
                SignalRow.state.in_(_OUTCOME_STATES),
                SignalRow.created_at < created_before,
                or_(
                    SignalRow.outcome.is_(None),
                    and_(
                        not_(func.jsonb_exists(SignalRow.outcome, "4h")),
                        not_(func.jsonb_exists(SignalRow.outcome, "error")),
                    ),
                ),
            )
            .order_by(SignalRow.created_at)
            .limit(limit)
        )
        async with self._sm() as session:
            rows = (await session.execute(stmt)).scalars().all()
        return [_to_signal(r) for r in rows]

    async def add_event_embedding(self, record: EmbeddingRecord) -> None:
        async with self._sm() as session:
            session.add(
                EventEmbeddingTable(
                    id=record.id,
                    news_event_id=record.news_event_id,
                    embedding=record.embedding,
                    instrument=record.instrument,
                    event_type=record.event_type,
                    fwd_return_5m=record.fwd_return_5m,
                    fwd_return_15m=record.fwd_return_15m,
                    fwd_return_1h=record.fwd_return_1h,
                    fwd_return_4h=record.fwd_return_4h,
                    occurred_at=record.occurred_at,
                )
            )
            await session.commit()

    async def analog_returns(self, instrument, event_type, embedding, k):
        stmt = (
            select(
                EventEmbeddingTable.fwd_return_5m,
                EventEmbeddingTable.fwd_return_15m,
                EventEmbeddingTable.fwd_return_1h,
                EventEmbeddingTable.fwd_return_4h,
            )
            .where(
                EventEmbeddingTable.instrument == instrument,
                EventEmbeddingTable.event_type == event_type,
            )
            .order_by(EventEmbeddingTable.embedding.cosine_distance(embedding))
            .limit(k)
        )
        async with self._sm() as session:
            rows = (await session.execute(stmt)).all()
        return [tuple(r) for r in rows]

    async def save_backtest(self, run: BacktestRun, report: BacktestReport) -> None:
        async with self._sm() as session:
            run_row = await session.get(BacktestRunRow, run.id)
            run_values = dict(
                id=run.id, created_at=run.created_at, params=run.params, dataset_ref=run.dataset_ref
            )
            if run_row is None:
                session.add(BacktestRunRow(**run_values))
            else:
                for key, value in run_values.items():
                    setattr(run_row, key, value)

            report_values = dict(
                run_id=report.run_id,
                by_event_type={k: v.model_dump() for k, v in report.by_event_type.items()},
                overall=report.overall.model_dump(),
            )
            report_row = await session.get(BacktestReportRow, report.run_id)
            if report_row is None:
                session.add(BacktestReportRow(**report_values))
            else:
                for key, value in report_values.items():
                    setattr(report_row, key, value)
            await session.commit()

    async def list_backtest_runs(self) -> list[BacktestRun]:
        async with self._sm() as session:
            rows = (
                await session.execute(
                    select(BacktestRunRow).order_by(BacktestRunRow.created_at.desc())
                )
            ).scalars().all()
        return [
            BacktestRun(id=r.id, created_at=r.created_at, params=r.params, dataset_ref=r.dataset_ref)
            for r in rows
        ]

    async def get_backtest_report(self, run_id: UUID) -> Optional[BacktestReport]:
        async with self._sm() as session:
            row = await session.get(BacktestReportRow, run_id)
        if row is None:
            return None
        return BacktestReport(
            run_id=row.run_id,
            by_event_type={k: Metrics(**v) for k, v in (row.by_event_type or {}).items()},
            overall=Metrics(**row.overall),
        )
