"""News ingestion adapters implementing the ``NewsSource`` interface.

* :class:`TreeNewsSource` — websocket (wss://news.treeofalpha.com/ws), per spec, with
  reconnect + heartbeat + backoff. The public ws did not stream in testing, so the
  frame parser is tolerant (handles bare items, wrapped envelopes, and lists).
* :class:`TreeNewsPollingSource` — polls the verified REST ``/api/history`` and emits
  newly-seen items. The reliable default.
* :class:`TelegramSource` — interface placeholder only (NOT implemented in v1).

All normalize into the contract :class:`~intelligence.contracts.NewsEvent`, reusing
``intelligence.datafeeds.treenews`` for symbol extraction and history fetches.
"""

from __future__ import annotations

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import AsyncIterator, Iterable, Optional

import websockets

from intelligence.contracts import NewsEvent
from intelligence.datafeeds.treenews import (
    DEFAULT_BASE_URL,
    extract_symbols,
    fetch_history,
)

logger = logging.getLogger("backend.adapters.news")


class NewsSource(ABC):
    """Yields normalized NewsEvents. Adding a source later must not touch the FSM."""

    @abstractmethod
    def stream(self) -> AsyncIterator[NewsEvent]: ...


# --- normalization (pure, tolerant) ----------------------------------------
def _candidate_items(payload) -> Iterable[dict]:
    if isinstance(payload, dict):
        if "title" in payload and ("time" in payload or "_id" in payload):
            yield payload
        else:
            for key in ("data", "news", "message", "payload", "body"):
                if key in payload:
                    yield from _candidate_items(payload[key])
    elif isinstance(payload, list):
        for item in payload:
            yield from _candidate_items(item)


def _text_or_none(value) -> Optional[str]:
    # Tree News `info` is sometimes a dict (e.g. quote-tweet metadata), not text.
    return value if isinstance(value, str) and value.strip() else None


def normalize_tree_item(item: dict) -> Optional[NewsEvent]:
    title = item.get("title")
    raw_time = item.get("time")
    if not title or raw_time is None:
        return None
    try:
        ms = int(raw_time)
    except (TypeError, ValueError):
        return None
    return NewsEvent(
        id=str(item.get("_id") or ms),
        source=str(item.get("source") or "tree_news"),
        received_at=datetime.now(timezone.utc),
        published_at=datetime.fromtimestamp(ms / 1000, tz=timezone.utc),
        title=str(title),
        body=_text_or_none(item.get("info")),
        symbols=extract_symbols(item.get("suggestions")),
        url=item.get("url") or None,
        raw=item,
    )


def frame_to_events(raw: str | bytes) -> list[NewsEvent]:
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        return []
    events = []
    for item in _candidate_items(payload):
        ev = normalize_tree_item(item)
        if ev is not None:
            events.append(ev)
    return events


# --- websocket source -------------------------------------------------------
class TreeNewsSource(NewsSource):
    def __init__(
        self,
        url: str = "wss://news.treeofalpha.com/ws",
        *,
        login_payload: Optional[dict] = None,
        max_backoff: float = 30.0,
    ) -> None:
        self.url = url
        self.login_payload = login_payload
        self.max_backoff = max_backoff

    async def stream(self) -> AsyncIterator[NewsEvent]:
        backoff = 1.0
        while True:
            try:
                async with websockets.connect(
                    self.url, open_timeout=15, ping_interval=20, ping_timeout=20
                ) as ws:
                    if self.login_payload is not None:
                        await ws.send(json.dumps(self.login_payload))
                    backoff = 1.0
                    logger.info("tree news ws connected: %s", self.url)
                    async for raw in ws:
                        for event in frame_to_events(raw):
                            yield event
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # reconnect on any drop
                logger.warning("tree news ws error (%s); reconnect in %.1fs", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, self.max_backoff)


# --- polling source (reliable) ---------------------------------------------
class TreeNewsPollingSource(NewsSource):
    def __init__(
        self, base_url: str = DEFAULT_BASE_URL, *, interval_s: float = 5.0, page_size: int = 50
    ) -> None:
        self.base_url = base_url
        self.interval_s = interval_s
        self.page_size = page_size

    async def stream(self) -> AsyncIterator[NewsEvent]:
        seen: set[str] = set()
        primed = False  # skip the initial backlog; only emit items seen after start
        while True:
            try:
                items = await asyncio.to_thread(
                    fetch_history, self.page_size, None, base_url=self.base_url
                )
                for item in sorted(items, key=lambda x: int(x.get("time", 0))):
                    key = str(item.get("_id"))
                    if key in seen:
                        continue
                    seen.add(key)
                    if not primed:
                        continue
                    event = normalize_tree_item(item)
                    if event is not None:
                        yield event
                primed = True
                if len(seen) > 5000:
                    seen = set(list(seen)[-2000:])
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("tree news poll error: %s", exc)
            await asyncio.sleep(self.interval_s)


class TelegramSource(NewsSource):
    """v1 placeholder — interface only, intentionally not implemented."""

    def stream(self) -> AsyncIterator[NewsEvent]:
        raise NotImplementedError("TelegramSource is not part of v1")


def make_news_source(settings) -> NewsSource:
    if settings.news_source_mode == "ws":
        login = {"login": settings.tree_news_api_key} if settings.tree_news_api_key else None
        return TreeNewsSource(settings.tree_news_ws_url, login_payload=login)
    return TreeNewsPollingSource(
        settings.tree_news_base_url, interval_s=settings.news_poll_interval_s
    )
