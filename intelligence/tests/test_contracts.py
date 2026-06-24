import pytest
from pydantic import ValidationError

from intelligence.contracts import InterpretedSignal
from intelligence.interpreter import build_tool


def _valid_payload(**over):
    base = dict(
        impact="high",
        event_type="macro_regime",
        instrument="BTCUSDT",
        direction="bullish",
        confidence=0.8,
        horizon="intraday",
        rationale="Fed surprise cut.",
    )
    base.update(over)
    return base


def test_interpreted_signal_valid():
    sig = InterpretedSignal(**_valid_payload())
    assert sig.instrument == "BTCUSDT"
    assert sig.confidence == 0.8


def test_confidence_bounds_enforced():
    with pytest.raises(ValidationError):
        InterpretedSignal(**_valid_payload(confidence=1.5))


def test_extra_field_forbidden():
    with pytest.raises(ValidationError):
        InterpretedSignal(**_valid_payload(extra="nope"))


def test_invalid_enum_rejected():
    with pytest.raises(ValidationError):
        InterpretedSignal(**_valid_payload(event_type="banana"))


def test_tool_schema_is_flat_and_complete():
    schema = build_tool()["input_schema"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "impact",
        "event_type",
        "instrument",
        "direction",
        "confidence",
        "horizon",
        "rationale",
    }
    # FLAT: no nested object properties (CONTRACT §2).
    for prop in schema["properties"].values():
        assert prop.get("type") != "object"
