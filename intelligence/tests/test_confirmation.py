"""Confirmation simulation: a constructed breakout confirms; a flat tape expires."""

from intelligence.config import PolicyConfig
from intelligence.confirmation import simulate_confirmation
from conftest import build_series, ts

POLICY = PolicyConfig(
    min_confidence=0.6,
    tradable_event_types=["macro_regime", "exploit", "depeg", "regulation"],
    window_seconds=180,
    pre_news_lookback_seconds=300,
    breakout_buffer_bps=5,
    momentum_lookback_seconds=60,
    volume_mult=1.5,
)

# 19 bars at 30s. Bars 0..12 are the flat pre-news tape; t0 = bar 12 (t=360s).
# Bar 15 (t=450s) is engineered to clear all three criteria.
N = 19
INTERVAL = 30
T0_SECONDS = 12 * INTERVAL  # 360


def _tape(breakout: bool):
    closes = [100.0] * N
    highs = [100.1] * N
    lows = [99.9] * N
    volumes = [1.0] * N
    if breakout:
        closes[14], highs[14], volumes[14] = 100.05, 100.05, 1.0  # no breakout yet
        closes[15], highs[15], volumes[15] = 100.25, 100.30, 2.0  # breakout bar
        closes[16], highs[16], volumes[16] = 100.30, 100.35, 2.0
        closes[17], highs[17], volumes[17] = 100.30, 100.35, 2.0
        closes[18], highs[18], volumes[18] = 100.30, 100.35, 2.0
    return build_series(
        closes, interval_s=INTERVAL, highs=highs, lows=lows, volumes=volumes
    )


def test_confirms_on_engineered_breakout():
    s = _tape(breakout=True)
    out = simulate_confirmation(s, ts(T0_SECONDS), "bullish", POLICY)
    assert out.confirmed is True
    assert out.trigger == "breakout+momentum+volume"
    assert out.price_at_confirm == 100.25  # bar 15 close
    assert out.price_at_signal == 100.0


def test_flat_tape_expires():
    s = _tape(breakout=False)
    out = simulate_confirmation(s, ts(T0_SECONDS), "bullish", POLICY)
    assert out.confirmed is False
    assert out.confirmed_at is None


def test_neutral_never_confirms():
    s = _tape(breakout=True)
    out = simulate_confirmation(s, ts(T0_SECONDS), "neutral", POLICY)
    assert out.confirmed is False
