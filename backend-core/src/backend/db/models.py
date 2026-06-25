"""SQLAlchemy ORM models for the CONTRACT §10 tables.

Nested contract objects (analog, confirmation, outcome, backtest metrics) are stored
as JSONB; the repository hydrates them back into Pydantic. The embedding column is a
pgvector ``vector(EMBEDDING_DIM)``.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Float, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from ..settings import get_settings
from .base import Base

EMBEDDING_DIM = get_settings().embedding_dim


class NewsEventRow(Base):
    __tablename__ = "news_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[str] = mapped_column(String)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    title: Mapped[str] = mapped_column(String)
    body: Mapped[str | None] = mapped_column(String, nullable=True)
    symbols: Mapped[list] = mapped_column(JSONB, default=list)
    url: Mapped[str | None] = mapped_column(String, nullable=True)
    raw: Mapped[dict] = mapped_column(JSONB, default=dict)


class SignalRow(Base):
    __tablename__ = "signals"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    news_event_id: Mapped[str] = mapped_column(String, index=True)
    instrument: Mapped[str] = mapped_column(String, index=True)
    direction: Mapped[str] = mapped_column(String)
    confidence: Mapped[float] = mapped_column(Float)
    event_type: Mapped[str] = mapped_column(String, index=True)
    state: Mapped[str] = mapped_column(String, index=True)
    # none_as_null=True so Python None -> SQL NULL (not JSON 'null'); otherwise
    # `outcome IS NULL` never matches and the backfiller can't find work.
    analog: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirm_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmation: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    outcome: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)


class EventEmbeddingRow(Base):
    __tablename__ = "event_embeddings"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    news_event_id: Mapped[str] = mapped_column(String, index=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    instrument: Mapped[str] = mapped_column(String, index=True)
    event_type: Mapped[str] = mapped_column(String, index=True)
    fwd_return_5m: Mapped[float | None] = mapped_column(Float, nullable=True)
    fwd_return_15m: Mapped[float | None] = mapped_column(Float, nullable=True)
    fwd_return_1h: Mapped[float | None] = mapped_column(Float, nullable=True)
    fwd_return_4h: Mapped[float | None] = mapped_column(Float, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BacktestRunRow(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    dataset_ref: Mapped[str] = mapped_column(String)


class BacktestReportRow(Base):
    __tablename__ = "backtest_reports"

    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("backtest_runs.id"), primary_key=True
    )
    by_event_type: Mapped[dict] = mapped_column(JSONB, default=dict)
    overall: Mapped[dict] = mapped_column(JSONB, default=dict)
