from datetime import datetime, timezone

from intelligence.contracts import NewsEvent
from intelligence.prefilter import NewsPreFilter


def _news(title: str, *, body: str | None = None, symbols: list[str] | None = None) -> NewsEvent:
    return NewsEvent(
        id=title,
        source="test",
        received_at=datetime.now(timezone.utc),
        title=title,
        body=body,
        symbols=symbols or [],
    )


def test_macro_headline_without_symbol_passes():
    f = NewsPreFilter()
    assert f.is_candidate(_news("Fed holds interest rates steady amid inflation"))


def test_exploit_headline_passes():
    f = NewsPreFilter()
    assert f.is_candidate(_news("Curve Finance pools drained of $50M in exploit"))


def test_listing_noise_is_dropped():
    f = NewsPreFilter()
    assert f.check(_news("FooToken lists on Binance spot market")) == "no tradable keyword/symbol"


def test_source_tagged_symbol_passes():
    f = NewsPreFilter()
    # no tradable keyword in the text, but a tracked symbol is source-tagged
    assert f.is_candidate(_news("Large wallet moves funds", symbols=["BTCUSDT"]))


def test_duplicate_headline_is_dropped():
    f = NewsPreFilter()
    news = _news("SEC approves spot Ethereum ETF")
    assert f.is_candidate(news)  # first time: passes
    assert f.check(news) == "duplicate"  # second time: deduped
