import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from intelligence.contracts import Signal

from backend.api.deps import get_repository
from backend.api.ws import ConnectionManager
from backend.db.repositories import InMemoryRepository
from backend.main import create_app


def _signal(state="TRADE_SIGNAL", instrument="BTCUSDT", event_type="exploit") -> Signal:
    now = datetime.now(timezone.utc)
    return Signal(
        id=uuid4(),
        news_event_id="n",
        instrument=instrument,
        direction="bullish",
        confidence=0.8,
        event_type=event_type,
        state=state,
        created_at=now,
        updated_at=now,
    )


def _client(repo) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_repository] = lambda: repo
    return TestClient(app)


def test_health():
    with _client(InMemoryRepository()) as c:
        r = c.get("/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}


def test_list_and_filter_signals():
    repo = InMemoryRepository()
    asyncio.run(repo.create_signal(_signal(state="TRADE_SIGNAL", instrument="BTCUSDT")))
    asyncio.run(repo.create_signal(_signal(state="EXPIRED", instrument="ETHUSDT")))
    with _client(repo) as c:
        assert len(c.get("/signals").json()) == 2
        only = c.get("/signals", params={"state": "TRADE_SIGNAL"}).json()
        assert len(only) == 1 and only[0]["instrument"] == "BTCUSDT"
        eth = c.get("/signals", params={"instrument": "ETHUSDT"}).json()
        assert len(eth) == 1 and eth[0]["state"] == "EXPIRED"


def test_get_signal_ok_and_404():
    repo = InMemoryRepository()
    sig = _signal()
    asyncio.run(repo.create_signal(sig))
    with _client(repo) as c:
        assert c.get(f"/signals/{sig.id}").status_code == 200
        assert c.get(f"/signals/{uuid4()}").status_code == 404


def test_backtest_routes_empty_and_404():
    with _client(InMemoryRepository()) as c:
        assert c.get("/backtest/runs").json() == []
        assert c.get(f"/backtest/runs/{uuid4()}").status_code == 404


def test_openapi_exposes_contract_paths():
    with _client(InMemoryRepository()) as c:
        paths = set(c.get("/openapi.json").json()["paths"])
    assert {
        "/signals",
        "/signals/{signal_id}",
        "/backtest/runs",
        "/backtest/runs/{run_id}",
        "/health",
    } <= paths


def test_ws_endpoint_connects():
    with _client(InMemoryRepository()) as c:
        with c.websocket_connect("/ws/signals"):
            pass  # a clean connect + close is the assertion


# --- ConnectionManager unit (async) ----------------------------------------
class _FakeWS:
    def __init__(self):
        self.sent = []
        self.accepted = False

    async def accept(self):
        self.accepted = True

    async def send_json(self, message):
        self.sent.append(message)


async def test_connection_manager_broadcast():
    manager = ConnectionManager()
    ws = _FakeWS()
    await manager.connect(ws)
    assert ws.accepted and manager.count == 1
    await manager.publish({"type": "signal.created"})
    assert ws.sent == [{"type": "signal.created"}]
    manager.disconnect(ws)
    await manager.publish({"x": 1})
    assert len(ws.sent) == 1 and manager.count == 0
