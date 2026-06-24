"""Datafeeds: pure transforms + pagination with a fake getter (no network)."""

import pandas as pd

from intelligence.datafeeds.binance import fetch_klines, klines_to_rows
from intelligence.datafeeds.treenews import (
    extract_symbols,
    fetch_news,
    news_item_to_row,
    news_to_frame,
)
from intelligence.loaders import load_news_csv
from intelligence.prices import PriceStore

# Two real-shape Binance kline rows (12-element arrays).
KLINE_PAGE = [
    [1700000000000, "100.0", "101.0", "99.5", "100.5", "12.0", 1700000059999, "x", 10, "a", "b", "0"],
    [1700000060000, "100.5", "102.0", "100.0", "101.5", "8.0", 1700000119999, "x", 7, "a", "b", "0"],
]

NEWS_ITEM = {
    "_id": "abc",
    "time": 1700000000000,
    "source": "Twitter",
    "title": "BTC pumps on ETF news",
    "suggestions": [{"coin": "BTC", "symbols": [{"exchange": "binance", "symbol": "BTCUSDT"}]}],
    "url": "https://x/y",
}


def test_klines_to_rows():
    rows = klines_to_rows("BTCUSDT", KLINE_PAGE)
    assert rows[0] == {
        "instrument": "BTCUSDT",
        "open_time": 1700000000000,
        "open": 100.0,
        "high": 101.0,
        "low": 99.5,
        "close": 100.5,
        "volume": 12.0,
    }


def test_fetch_klines_paginates_by_open_time():
    page2 = [[1700000120000, "101.5", "103.0", "101.0", "102.5", "5.0", 1700000179999, "x", 3, "a", "b", "0"]]
    calls = []

    def fake_get(url, params):
        calls.append(params)
        return KLINE_PAGE if len(calls) == 1 else (page2 if len(calls) == 2 else [])

    rows = fetch_klines(
        "BTCUSDT", "1m", 1700000000000, 1700000300000, get_json=fake_get, page_limit=2, pause=0
    )
    assert len(rows) == 3
    # second request starts one interval past the last open_time of page 1
    assert calls[1]["startTime"] == 1700000060000 + 60_000


def test_extract_symbols_dedup_and_empty():
    sug = [{"symbols": [{"exchange": "binance-futures", "symbol": "ZRXUSDT"}, {"exchange": "binance", "symbol": "ZRXUSDT"}]}]
    assert extract_symbols(sug) == ["ZRXUSDT"]
    assert extract_symbols([]) == []
    assert extract_symbols("[]") == []  # string form


def test_news_item_to_row():
    row = news_item_to_row(NEWS_ITEM)
    assert row["id"] == "abc"
    assert row["title"] == "BTC pumps on ETF news"
    assert row["symbols"] == "BTCUSDT"
    assert row["published_at"].startswith("2023-11-14T")  # 1700000000000 ms


def test_fetch_news_pages_backward():
    page1 = [{"_id": "1", "time": 200, "title": "a"}, {"_id": "2", "time": 150, "title": "b"}]
    page2 = [{"_id": "3", "time": 100, "title": "c"}]

    def fake_get(url, params):
        before = params.get("before")
        if before is None:
            return page1
        if before == 150:  # oldest of page1
            return page2
        return []

    items = fetch_news(pages=5, page_size=2, get_json=fake_get, pause=0)
    assert [it["_id"] for it in items] == ["1", "2", "3"]


def test_outputs_load_into_backtest_loaders(tmp_path):
    # price CSV -> PriceStore
    kpath = tmp_path / "klines.csv"
    pd.DataFrame(klines_to_rows("BTCUSDT", KLINE_PAGE)).to_csv(kpath, index=False)
    store = PriceStore.from_csv(str(kpath))
    assert store.get("BTCUSDT") is not None

    # news CSV -> NewsEvent[]
    npath = tmp_path / "news.csv"
    news_to_frame([NEWS_ITEM]).to_csv(npath, index=False)
    events = load_news_csv(str(npath))
    assert events[0].title == "BTC pumps on ETF news"
    assert events[0].symbols == ["BTCUSDT"]
