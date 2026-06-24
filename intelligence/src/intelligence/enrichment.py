"""pgvector analog enrichment + corpus seeding.

``enrich`` retrieves the k most similar past events (same instrument + event_type,
then cosine on the embedding) and aggregates their forward returns into
:class:`~intelligence.contracts.AnalogStats`. ``seed_store`` writes processed
events into the SAME ``event_embeddings`` table — backtest seed and live analog
retrieval share one pipeline (CONTRACT §10).

The pure aggregation (:func:`aggregate_analogs`) and row construction
(:func:`build_embedding_row`) are DB-free and unit-tested; only ``enrich`` /
``seed_store`` need a live connection (passed in by the caller — this library never
opens its own).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Optional, Sequence

import numpy as np

from .contracts import RETURN_HORIZONS, AnalogStats, EventEmbeddingRow, NewsEvent, Signal
from .embeddings import Embedder, get_embedder
from .prices import PriceSeries, PriceStore
from .returns import forward_returns

logger = logging.getLogger("intelligence.enrichment")


def analog_text(instrument: str, event_type: str, summary: str = "") -> str:
    """The text we embed for retrieval: instrument + event_type + news summary."""
    return f"{instrument} {event_type} {summary}".strip()


def _vector_literal(vec: Sequence[float]) -> str:
    # pgvector accepts a bracketed string cast to ::vector — portable, no adapter.
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def aggregate_analogs(
    rows: Sequence[Sequence[Optional[float]]], k: int
) -> AnalogStats:
    """Aggregate analog forward returns. ``rows`` align to RETURN_HORIZONS order."""
    columns: dict[str, list[float]] = {h: [] for h in RETURN_HORIZONS}
    for row in rows:
        for horizon, value in zip(RETURN_HORIZONS, row):
            if value is not None:
                columns[horizon].append(float(value))

    mean_return, hit_rate, dispersion = {}, {}, {}
    for horizon in RETURN_HORIZONS:
        vals = columns[horizon]
        if vals:
            arr = np.asarray(vals, dtype=float)
            mean_return[horizon] = float(arr.mean())
            hit_rate[horizon] = float((arr > 0).mean())
            dispersion[horizon] = float(arr.std())
        else:
            mean_return[horizon] = 0.0
            hit_rate[horizon] = 0.0
            dispersion[horizon] = 0.0

    return AnalogStats(
        k=k,
        sample_size=len(rows),
        mean_return=mean_return,
        hit_rate=hit_rate,
        dispersion=dispersion,
    )


def _query_analogs(
    conn: Any, instrument: str, event_type: str, vec: Sequence[float], k: int
) -> list[tuple]:
    sql = (
        "SELECT fwd_return_5m, fwd_return_15m, fwd_return_1h, fwd_return_4h "
        "FROM event_embeddings "
        "WHERE instrument = %s AND event_type = %s "
        "ORDER BY embedding <=> %s::vector "
        "LIMIT %s"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (instrument, event_type, _vector_literal(vec), k))
        return list(cur.fetchall())


def _lookup_news_summary(conn: Any, news_event_id: str) -> str:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT title, body FROM news_events WHERE id = %s", (news_event_id,)
        )
        row = cur.fetchone()
    if not row:
        return ""
    return " ".join(str(p) for p in row if p)


def enrich(
    signal: Signal,
    conn: Any,
    *,
    news_text: Optional[str] = None,
    embedder: Optional[Embedder] = None,
    k: int = 5,
) -> AnalogStats:
    """Live analog enrichment (CONTRACT §3). ``news_text`` lets the caller pass the
    summary directly; otherwise it is looked up from ``news_events`` by id."""
    embedder = embedder or get_embedder("stub")
    summary = news_text if news_text is not None else _lookup_news_summary(
        conn, signal.news_event_id
    )
    vec = embedder.embed(analog_text(signal.instrument, signal.event_type, summary))
    rows = _query_analogs(conn, signal.instrument, signal.event_type, vec, k)
    stats = aggregate_analogs(rows, k)
    if stats.sample_size < k:
        logger.info(
            "thin analog corpus for %s/%s: %d of %d requested",
            signal.instrument,
            signal.event_type,
            stats.sample_size,
            k,
        )
    return stats


def build_embedding_row(
    news: NewsEvent,
    instrument: str,
    event_type: str,
    series: PriceSeries,
    embedder: Embedder,
    *,
    occurred_at: Optional[datetime] = None,
) -> EventEmbeddingRow:
    """Build one event_embeddings row: embedding + raw forward returns (CONTRACT §10).

    Forward returns are stored RAW (not direction-adjusted) — the corpus describes
    what the market actually did, and the new signal's direction is applied at
    retrieval time."""
    t0 = occurred_at or news.published_at or news.received_at
    raw = forward_returns(series, t0)
    summary = " ".join(p for p in (news.title, news.body) if p)
    vec = embedder.embed(analog_text(instrument, event_type, summary))
    return EventEmbeddingRow(
        id=uuid.uuid4(),
        news_event_id=news.id,
        embedding=vec,
        instrument=instrument,
        event_type=event_type,
        fwd_return_5m=raw["5m"],
        fwd_return_15m=raw["15m"],
        fwd_return_1h=raw["1h"],
        fwd_return_4h=raw["4h"],
        occurred_at=t0,
    )


def _insert_rows(conn: Any, rows: Sequence[EventEmbeddingRow]) -> None:
    sql = (
        "INSERT INTO event_embeddings "
        "(id, news_event_id, embedding, instrument, event_type, "
        " fwd_return_5m, fwd_return_15m, fwd_return_1h, fwd_return_4h, occurred_at) "
        "VALUES (%s, %s, %s::vector, %s, %s, %s, %s, %s, %s, %s)"
    )
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                sql,
                (
                    str(r.id),
                    r.news_event_id,
                    _vector_literal(r.embedding),
                    r.instrument,
                    r.event_type,
                    r.fwd_return_5m,
                    r.fwd_return_15m,
                    r.fwd_return_1h,
                    r.fwd_return_4h,
                    r.occurred_at,
                ),
            )
    conn.commit()


def seed_store(
    news_csv: str,
    price_csv: str,
    conn: Any,
    *,
    embedder: Optional[Embedder] = None,
    model: Optional[str] = None,
    interpret_fn=None,
) -> int:
    """Process a historical dataset and write rows into ``event_embeddings``.

    Returns the number of rows inserted. Interpretation uses ``interpret_fn`` (a
    fake offline, or the real Anthropic interpreter live)."""
    from .backtest import _default_interpret_fn, _ensure_news, _ensure_store

    embedder = embedder or get_embedder("stub")
    interpret_fn = interpret_fn or _default_interpret_fn(model)
    news_list = _ensure_news(news_csv)
    store: PriceStore = _ensure_store(price_csv)

    rows: list[EventEmbeddingRow] = []
    for news in news_list:
        signal = interpret_fn(news)
        series = store.get(signal.instrument)
        if series is None:
            continue
        rows.append(
            build_embedding_row(
                news, signal.instrument, signal.event_type, series, embedder
            )
        )

    if rows:
        _insert_rows(conn, rows)
    logger.info("seed_store inserted %d event_embeddings rows", len(rows))
    return len(rows)
