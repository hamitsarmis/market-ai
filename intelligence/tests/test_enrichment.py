from datetime import datetime, timezone
from uuid import uuid4

import pytest

from intelligence.contracts import NewsEvent, Signal
from intelligence.embeddings import StubEmbedder
from intelligence.enrichment import aggregate_analogs, build_embedding_row, enrich
from conftest import build_series, ts


def test_aggregate_analogs_basic():
    rows = [
        (0.01, 0.02, 0.03, 0.04),
        (-0.01, 0.00, 0.01, 0.02),
    ]
    stats = aggregate_analogs(rows, k=5)
    assert stats.k == 5
    assert stats.sample_size == 2
    assert stats.mean_return["5m"] == pytest.approx(0.0)
    assert stats.hit_rate["1h"] == pytest.approx(1.0)  # 0.03 and 0.01 both > 0
    assert stats.dispersion["5m"] == pytest.approx(0.01)


def test_aggregate_analogs_empty():
    stats = aggregate_analogs([], k=5)
    assert stats.sample_size == 0
    assert stats.mean_return["1h"] == 0.0


def test_build_embedding_row():
    closes = [100.0 + 0.1 * i for i in range(300)]
    series = build_series(closes, interval_s=60)
    news = NewsEvent(
        id="evt-1",
        source="synthetic",
        received_at=ts(0),
        published_at=ts(0),
        title="exploit drains bridge",
    )
    row = build_embedding_row(
        news, "BTCUSDT", "exploit", series, StubEmbedder(dim=8)
    )
    assert len(row.embedding) == 8
    assert row.instrument == "BTCUSDT"
    assert row.event_type == "exploit"
    assert row.fwd_return_1h == pytest.approx(0.06)


# --- enrich() with a fake DB connection -------------------------------------
class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _FakeConn:
    def __init__(self, rows):
        self._rows = rows

    def cursor(self):
        return _FakeCursor(self._rows)

    def commit(self):
        pass


def _signal():
    now = datetime.now(timezone.utc)
    return Signal(
        id=uuid4(),
        news_event_id="evt-1",
        instrument="BTCUSDT",
        direction="bullish",
        confidence=0.7,
        event_type="exploit",
        state="ANALYZED",
        created_at=now,
        updated_at=now,
    )


def test_enrich_aggregates_query_rows():
    rows = [(0.01, 0.02, 0.03, 0.04), (0.00, 0.01, 0.02, 0.03)]
    stats = enrich(
        _signal(), _FakeConn(rows), news_text="bridge exploit", embedder=StubEmbedder(dim=8)
    )
    assert stats.sample_size == 2
    assert stats.k == 5
    assert stats.mean_return["1h"] == pytest.approx(0.025)
