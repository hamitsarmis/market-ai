"""WebSocket fan-out (CONTRACT §8): server → client signal.created / signal.updated.

The :class:`ConnectionManager` is the FSM's broadcaster: ``publish(message)`` sends to
every connected client. v1 has no client→server commands; clients listen passively.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger("backend.ws")

router = APIRouter()


class ConnectionManager:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    @property
    def count(self) -> int:
        return len(self._clients)

    async def publish(self, message: dict) -> None:
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


@router.websocket("/ws/signals")
async def ws_signals(ws: WebSocket) -> None:
    manager: ConnectionManager = ws.app.state.manager
    await manager.connect(ws)
    try:
        # Keep the socket open; ignore any client input (v1 is listen-only).
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ws)
    except Exception:
        manager.disconnect(ws)
