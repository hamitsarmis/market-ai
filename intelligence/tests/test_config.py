from intelligence.config import PolicyConfig, load_policy


def test_load_policy_defaults_from_repo():
    pol = load_policy()
    assert pol.min_confidence == 0.6
    assert "macro_regime" in pol.tradable_event_types
    assert "listing" not in pol.tradable_event_types
    assert pol.window_seconds == 180


def test_load_policy_explicit_path(tmp_path):
    p = tmp_path / "pol.yaml"
    p.write_text(
        "min_confidence: 0.7\n"
        "tradable_event_types: [exploit]\n"
        "window_seconds: 120\n"
        "pre_news_lookback_seconds: 200\n"
        "breakout_buffer_bps: 3\n"
        "momentum_lookback_seconds: 30\n"
        "volume_mult: 2.0\n"
    )
    pol = load_policy(p)
    assert isinstance(pol, PolicyConfig)
    assert pol.min_confidence == 0.7
    assert pol.tradable_event_types == ["exploit"]
    assert pol.volume_mult == 2.0


def test_load_strategy_from_yaml():
    from intelligence.config import load_strategy

    s = load_strategy()  # locates policy/exploit-strategy.yaml
    assert s.name == "exploit_v1"
    assert s.event_type == "exploit"
    assert 0.0 <= s.min_confidence <= 1.0
    assert s.entry in ("news", "confirmation")
    assert s.take_profit > 0 and s.stop_loss > 0
    assert s.max_hold_min > 0
