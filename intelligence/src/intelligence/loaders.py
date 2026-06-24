"""CSV loaders for the offline backtest / seed paths.

Kept tolerant: column names vary across news exports. Price CSVs go through
``PriceStore.from_csv`` (canonical kline columns + an ``instrument`` column).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

from .contracts import NewsEvent


def _parse_dt(value) -> Optional[datetime]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        ts = pd.to_datetime(value, utc=True)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    return ts.to_pydatetime()


def _opt_str(value) -> Optional[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    s = str(value).strip()
    return s or None


def _parse_symbols(value) -> list[str]:
    s = _opt_str(value)
    if not s:
        return []
    for sep in ("|", ";", ","):
        if sep in s:
            return [p.strip() for p in s.split(sep) if p.strip()]
    return [s]


def load_news_csv(path: str) -> list[NewsEvent]:
    """Load a historical news CSV into NewsEvent objects.

    Recognized columns (all flexible): id, source, received_at|timestamp|time,
    published_at, title, body, symbols, url. A row with no id gets a content hash.
    """
    df = pd.read_csv(path)
    cols = set(df.columns)
    events: list[NewsEvent] = []
    for _, row in df.iterrows():
        received = (
            _parse_dt(row.get("received_at"))
            or _parse_dt(row.get("timestamp"))
            or _parse_dt(row.get("time"))
            or datetime.now(timezone.utc)
        )
        title = _opt_str(row.get("title")) or ""
        rid = _opt_str(row.get("id")) or hashlib.sha256(
            f"{received.isoformat()}|{title}".encode("utf-8")
        ).hexdigest()[:16]
        events.append(
            NewsEvent(
                id=rid,
                source=_opt_str(row.get("source")) or "tree_news",
                received_at=received,
                published_at=_parse_dt(row.get("published_at")) if "published_at" in cols else None,
                title=title,
                body=_opt_str(row.get("body")) if "body" in cols else None,
                symbols=_parse_symbols(row.get("symbols")) if "symbols" in cols else [],
                url=_opt_str(row.get("url")) if "url" in cols else None,
                raw={k: (None if pd.isna(v) else v) for k, v in row.to_dict().items()},
            )
        )
    return events
