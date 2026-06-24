"""Interpreter tests with a fake Anthropic client (no network, no API key)."""

from datetime import datetime, timezone

import pytest

from intelligence.contracts import NewsEvent
from intelligence.interpreter import _extract_tool_input, interpret


class FakeBlock:
    def __init__(self, type_, input_=None):
        self.type = type_
        self.input = input_


class FakeResponse:
    def __init__(self, content):
        self.content = content


class FakeMessages:
    def __init__(self, response):
        self._response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class FakeClient:
    def __init__(self, response):
        self.messages = FakeMessages(response)


def _news():
    return NewsEvent(
        id="evt-1",
        source="tree_news",
        received_at=datetime.now(timezone.utc),
        title="Fed delivers surprise 50bp cut",
    )


PAYLOAD = {
    "impact": "high",
    "event_type": "macro_regime",
    "instrument": "BTCUSDT",
    "direction": "bullish",
    "confidence": 0.82,
    "horizon": "intraday",
    "rationale": "A surprise cut is risk-on for crypto.",
}


def test_interpret_parses_tool_use():
    client = FakeClient(
        FakeResponse([FakeBlock("text"), FakeBlock("tool_use", PAYLOAD)])
    )
    sig = interpret(_news(), model="test-model", client=client)
    assert sig.direction == "bullish"
    assert sig.confidence == pytest.approx(0.82)

    sent = client.messages.calls[0]
    assert sent["model"] == "test-model"
    assert sent["tool_choice"] == {"type": "tool", "name": "emit_interpreted_signal"}
    assert sent["tools"][0]["name"] == "emit_interpreted_signal"


def test_interpret_raises_without_tool_use():
    client = FakeClient(FakeResponse([FakeBlock("text")]))
    with pytest.raises(ValueError):
        interpret(_news(), model="test-model", client=client)


def test_extract_tool_input_accepts_dict_blocks():
    resp = {"content": [{"type": "tool_use", "input": {"a": 1}}]}
    assert _extract_tool_input(resp) == {"a": 1}
