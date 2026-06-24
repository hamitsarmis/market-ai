import pytest

from intelligence.returns import apply_direction, forward_returns
from conftest import build_series, ts


def test_forward_returns_linear_uptrend():
    # 300 one-minute bars, close = 100 + 0.1*i  (covers 5m..4h)
    closes = [100.0 + 0.1 * i for i in range(300)]
    s = build_series(closes, interval_s=60)
    fr = forward_returns(s, ts(0))
    assert fr["5m"] == pytest.approx(0.005)  # bar 5 -> 100.5
    assert fr["15m"] == pytest.approx(0.015)  # bar 15 -> 101.5
    assert fr["1h"] == pytest.approx(0.06)  # bar 60 -> 106
    assert fr["4h"] == pytest.approx(0.24)  # bar 240 -> 124


def test_forward_returns_none_when_out_of_range():
    s = build_series([100.0, 101.0], interval_s=60)
    fr = forward_returns(s, ts(0))
    assert fr["1h"] is None  # not enough data


def test_apply_direction():
    raw = {"5m": 0.01, "1h": -0.02}
    assert apply_direction(raw, "bullish") == {"5m": 0.01, "1h": -0.02}
    assert apply_direction(raw, "bearish") == {"5m": -0.01, "1h": 0.02}
    assert apply_direction(raw, "neutral") == {"5m": None, "1h": None}
