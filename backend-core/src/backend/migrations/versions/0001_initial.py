"""initial schema (CONTRACT §10)

Revision ID: 0001_initial
Revises:
Create Date: 2026-06-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Must match backend.db.models.EMBEDDING_DIM (settings.embedding_dim). Change both
# (and add a migration) if you switch to an embedder with a different dimension.
EMBEDDING_DIM = 1024


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "news_events",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=True),
        sa.Column("symbols", postgresql.JSONB(), nullable=True),
        sa.Column("url", sa.String(), nullable=True),
        sa.Column("raw", postgresql.JSONB(), nullable=True),
    )

    op.create_table(
        "signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("news_event_id", sa.String(), nullable=False),
        sa.Column("instrument", sa.String(), nullable=False),
        sa.Column("direction", sa.String(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("analog", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirm_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmation", postgresql.JSONB(), nullable=True),
        sa.Column("outcome", postgresql.JSONB(), nullable=True),
    )
    op.create_index("ix_signals_news_event_id", "signals", ["news_event_id"])
    op.create_index("ix_signals_instrument", "signals", ["instrument"])
    op.create_index("ix_signals_event_type", "signals", ["event_type"])
    op.create_index("ix_signals_state", "signals", ["state"])

    op.create_table(
        "event_embeddings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("news_event_id", sa.String(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.Column("instrument", sa.String(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("fwd_return_5m", sa.Float(), nullable=True),
        sa.Column("fwd_return_15m", sa.Float(), nullable=True),
        sa.Column("fwd_return_1h", sa.Float(), nullable=True),
        sa.Column("fwd_return_4h", sa.Float(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_event_embeddings_instrument", "event_embeddings", ["instrument"])
    op.create_index("ix_event_embeddings_event_type", "event_embeddings", ["event_type"])

    op.create_table(
        "backtest_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("params", postgresql.JSONB(), nullable=True),
        sa.Column("dataset_ref", sa.String(), nullable=False),
    )

    op.create_table(
        "backtest_reports",
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("backtest_runs.id"),
            primary_key=True,
        ),
        sa.Column("by_event_type", postgresql.JSONB(), nullable=True),
        sa.Column("overall", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("backtest_reports")
    op.drop_table("backtest_runs")
    op.drop_table("event_embeddings")
    op.drop_table("signals")
    op.drop_table("news_events")
