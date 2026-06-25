import json

from backend.adapters.news import (
    TreeNewsPollingSource,
    frame_to_events,
    make_news_source,
    normalize_tree_item,
)
from backend.settings import Settings

ITEM = {
    "_id": "abc",
    "time": 1700000000000,
    "source": "Twitter",
    "title": "BTC ETF approved",
    "info": "body text",
    "suggestions": [{"symbols": [{"exchange": "binance", "symbol": "BTCUSDT"}]}],
    "url": "http://x",
}


def test_normalize_tree_item():
    ev = normalize_tree_item(ITEM)
    assert ev is not None
    assert ev.id == "abc"
    assert ev.title == "BTC ETF approved"
    assert ev.symbols == ["BTCUSDT"]
    assert ev.body == "body text"
    assert ev.published_at.year == 2023
    assert ev.received_at.tzinfo is not None  # received = now (aware)


def test_normalize_rejects_non_news():
    assert normalize_tree_item({"foo": "bar"}) is None
    assert normalize_tree_item({"title": "x"}) is None  # no time


def test_normalize_tolerates_dict_info():
    # Tree News `info` is sometimes a dict (quote-tweet metadata), not a string.
    ev = normalize_tree_item({**ITEM, "info": {"twitterId": "1", "isSelfReply": False}})
    assert ev is not None
    assert ev.body is None


def test_frame_to_events_bare_wrapped_list():
    assert len(frame_to_events(json.dumps(ITEM))) == 1
    assert len(frame_to_events(json.dumps([ITEM, ITEM]))) == 2
    assert len(frame_to_events(json.dumps({"type": "news", "data": ITEM}))) == 1
    assert frame_to_events("not json") == []
    assert frame_to_events(json.dumps({"ping": 1})) == []


def test_make_news_source_defaults_to_polling():
    assert isinstance(make_news_source(Settings()), TreeNewsPollingSource)
