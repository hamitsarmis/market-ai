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


def test_geopolitical_headlines_pass_without_symbol():
    """Risk-on/risk-off geopolitics moves crypto; these used to be dropped unless the
    headline happened to name BTC/ETH. The interpreter labels them macro_regime."""
    f = NewsPreFilter()
    for title in (
        "Trump says the US will strike Iran",           # 'iran'
        "Trump announces ceasefire with Iran",          # 'ceasefire'
        "Israel launches airstrikes on nuclear sites",  # 'airstrikes'/'nuclear'
        "Russia escalates war in Ukraine",              # 'war'/'russia'
        "China moves troops near Taiwan",               # 'troops'/'china'
    ):
        assert f.is_candidate(_news(title)), title


def test_finance_homonyms_do_not_trip_the_geopolitics_keywords():
    """'strike' (strike price / labour strike) and 'conflict' (conflict of interest)
    are deliberately NOT keywords — they'd pass unrelated finance noise to the LLM."""
    f = NewsPreFilter()
    assert f.check(_news("FooToken option strike price rises")) == "no tradable keyword/symbol"
    assert f.check(_news("Analyst flags a conflict at FooDAO")) == "no tradable keyword/symbol"


def test_known_false_positive_interest_is_tolerated():
    """Pre-existing (not from the geopolitics words): 'interest' — meant for interest
    rates — also matches 'conflict of interest'. The filter is recall-oriented (a
    wasted interpreter call is cheaper than a missed event), so this is documented
    rather than fixed."""
    f = NewsPreFilter()
    assert f.is_candidate(_news("Analyst flags conflict of interest at FooDAO"))
