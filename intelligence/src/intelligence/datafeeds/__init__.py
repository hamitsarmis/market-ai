"""Historical data acquisition for the backtest.

These are **batch/historical** fetchers that produce the CSV schemas the backtest
already consumes (``PriceStore.from_csv`` / ``load_news_csv``):

* :mod:`intelligence.datafeeds.binance` — Binance public REST klines,
* :mod:`intelligence.datafeeds.treenews` — Tree of Alpha ``/api/history`` news.

They are distinct from backend-core's *live* streaming adapters (`PriceFeed`
websocket, `TreeNewsSource` websocket). backend-core may later reuse
``binance.fetch_klines`` for its historical-klines REST helper, but the live
websocket paths belong there, not here.

CLI: ``python -m intelligence.datafeeds {klines|news|dataset} ...``
"""

from .binance import fetch_klines, fetch_klines_csv, klines_to_rows
from .treenews import (
    extract_symbols,
    fetch_news,
    fetch_news_csv,
    news_item_to_row,
    news_to_frame,
)

__all__ = [
    "fetch_klines",
    "fetch_klines_csv",
    "klines_to_rows",
    "fetch_news",
    "fetch_news_csv",
    "news_to_frame",
    "news_item_to_row",
    "extract_symbols",
]
