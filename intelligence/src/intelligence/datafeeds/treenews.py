"""Tree of Alpha news history → the backtest's news CSV.

Endpoint: ``GET {base}/api/history?limit=N&before=<epoch_ms>`` (public). Items carry
``time`` (epoch-ms), ``title``, ``source``, ``url`` and ``suggestions`` (a list of
coin → exchange-symbol mappings); there is no top-level ``symbols`` field, so we
derive symbol hints from ``suggestions``.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

from .http import JsonGetter, http_get_json

logger = logging.getLogger("intelligence.datafeeds.treenews")

DEFAULT_BASE_URL = "https://news.treeofalpha.com"
MAX_PAGE = 1000

NEWS_COLUMNS = ["id", "source", "received_at", "published_at", "title", "body", "symbols", "url"]


def extract_symbols(suggestions) -> list[str]:
    """Pull deduped exchange symbols (e.g. BTCUSDT) out of a `suggestions` value."""
    if not suggestions:
        return []
    if isinstance(suggestions, str):
        try:
            suggestions = json.loads(suggestions)
        except (ValueError, TypeError):
            return []
    out: list[str] = []
    for sug in suggestions:
        for mapping in sug.get("symbols", []) or []:
            sym = mapping.get("symbol")
            if sym and sym not in out:
                out.append(sym)
    return out


def news_item_to_row(item: dict) -> dict:
    ms = int(item["time"])
    iso = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()
    return {
        "id": str(item.get("_id") or ms),
        "source": item.get("source") or "tree_news",
        "received_at": iso,
        "published_at": iso,
        "title": item.get("title") or "",
        # `info` is sometimes a dict (quote-tweet metadata), not text.
        "body": item.get("info") if isinstance(item.get("info"), str) else "",
        "symbols": "|".join(extract_symbols(item.get("suggestions"))),
        "url": item.get("url") or "",
    }


def fetch_history(
    limit: int,
    before: Optional[int] = None,
    *,
    base_url: str = DEFAULT_BASE_URL,
    get_json: JsonGetter = http_get_json,
) -> list[dict]:
    params: dict = {"limit": min(limit, MAX_PAGE)}
    if before is not None:
        params["before"] = before
    return get_json(f"{base_url}/api/history", params)


def fetch_news(
    *,
    pages: int = 5,
    page_size: int = MAX_PAGE,
    before: Optional[int] = None,
    until_ms: Optional[int] = None,
    base_url: str = DEFAULT_BASE_URL,
    get_json: JsonGetter = http_get_json,
    pause: float = 0.3,
) -> list[dict]:
    """Page backward through history. Stops at ``pages`` or when older than ``until_ms``."""
    seen: set[str] = set()
    items: list[dict] = []
    cursor = before
    for _ in range(pages):
        raw = fetch_history(page_size, cursor, base_url=base_url, get_json=get_json)
        if not raw:
            break
        added = 0
        for it in raw:
            key = str(it.get("_id"))
            if key in seen:
                continue
            seen.add(key)
            items.append(it)
            added += 1
        oldest = min(int(it["time"]) for it in raw if it.get("time"))
        cursor = oldest
        if added == 0 or (until_ms is not None and oldest <= until_ms):
            break
        if pause:
            time.sleep(pause)

    if until_ms is not None:
        items = [it for it in items if int(it.get("time", 0)) >= until_ms]
    logger.info("fetched %d news items", len(items))
    return items


def news_to_frame(items: list[dict]) -> pd.DataFrame:
    rows = [news_item_to_row(it) for it in items if it.get("time")]
    rows.sort(key=lambda r: r["published_at"])
    return pd.DataFrame(rows, columns=NEWS_COLUMNS)


def fetch_news_csv(
    out_path: str,
    *,
    pages: int = 5,
    page_size: int = MAX_PAGE,
    before: Optional[int] = None,
    until_ms: Optional[int] = None,
    base_url: str = DEFAULT_BASE_URL,
    get_json: JsonGetter = http_get_json,
) -> pd.DataFrame:
    items = fetch_news(
        pages=pages,
        page_size=page_size,
        before=before,
        until_ms=until_ms,
        base_url=base_url,
        get_json=get_json,
    )
    frame = news_to_frame(items)
    if out_path:
        frame.to_csv(out_path, index=False)
    return frame
