"""Tiny JSON GET with retry/backoff. Injectable so fetchers test without network."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

import httpx

logger = logging.getLogger("intelligence.datafeeds.http")

# A getter takes (url, params) and returns parsed JSON. Tests pass a fake.
JsonGetter = Callable[[str, Optional[dict]], Any]

_RETRY_STATUS = {408, 418, 429, 500, 502, 503, 504}


def http_get_json(
    url: str,
    params: Optional[dict] = None,
    *,
    timeout: float = 20.0,
    retries: int = 4,
    backoff: float = 0.5,
    client: Optional[httpx.Client] = None,
) -> Any:
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            getter = client.get if client is not None else httpx.get
            resp = getter(url, params=params, timeout=timeout)
            if resp.status_code in _RETRY_STATUS:
                wait = backoff * (2**attempt)
                logger.warning("HTTP %s from %s; retry in %.1fs", resp.status_code, url, wait)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:  # network/timeout
            last_exc = exc
            time.sleep(backoff * (2**attempt))
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"GET {url} failed after {retries} retries")
