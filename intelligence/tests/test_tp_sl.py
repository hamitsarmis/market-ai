from intelligence.tp_sl import Bar, simulate_tp_sl


def test_long_hits_take_profit():
    # entry 100; second bar's high 101.0 == +1.0% >= tp 0.8%
    bars = [Bar(high=100.5, low=99.9, close=100.2), Bar(high=101.0, low=100.3, close=100.8)]
    r = simulate_tp_sl(bars, 100.0, "bullish", tp=0.008, sl=0.005, max_hold_bars=10)
    assert r.reason == "tp" and r.ret == 0.008 and r.bars_held == 2


def test_long_hits_stop_loss():
    bars = [Bar(high=100.1, low=99.4, close=99.5)]  # low 99.4 == -0.6% <= -sl 0.5%
    r = simulate_tp_sl(bars, 100.0, "bullish", tp=0.008, sl=0.005, max_hold_bars=10)
    assert r.reason == "sl" and r.ret == -0.005 and r.bars_held == 1


def test_time_exit_at_close_when_neither_hit():
    bars = [Bar(high=100.2, low=99.8, close=100.1), Bar(high=100.3, low=99.9, close=100.15)]
    r = simulate_tp_sl(bars, 100.0, "bullish", tp=0.02, sl=0.02, max_hold_bars=10)
    assert r.reason == "time"
    assert r.ret == (100.15 - 100.0) / 100.0  # last close, direction-adjusted (long)


def test_both_hit_same_bar_is_conservative_sl():
    # one bar spanning both +1% and -1%; we can't know order → assume SL
    bars = [Bar(high=101.0, low=99.0, close=100.0)]
    r = simulate_tp_sl(bars, 100.0, "bullish", tp=0.008, sl=0.005, max_hold_bars=10)
    assert r.reason == "sl" and r.ret == -0.005


def test_short_take_profit_and_stop_are_mirrored():
    # bearish: price DOWN is favorable. low 99.0 == +1.0% favorable → tp
    tp_bars = [Bar(high=100.1, low=99.0, close=99.2)]
    r = simulate_tp_sl(tp_bars, 100.0, "bearish", tp=0.008, sl=0.005, max_hold_bars=10)
    assert r.reason == "tp" and r.ret == 0.008
    # bearish: price UP is adverse. high 100.6 == -0.6% adverse → sl
    sl_bars = [Bar(high=100.6, low=99.95, close=100.5)]
    r = simulate_tp_sl(sl_bars, 100.0, "bearish", tp=0.008, sl=0.005, max_hold_bars=10)
    assert r.reason == "sl" and r.ret == -0.005


def test_max_hold_truncates_window():
    # TP only reachable on bar 3, but max_hold_bars=2 → time exit before it
    bars = [
        Bar(high=100.2, low=99.9, close=100.1),
        Bar(high=100.3, low=99.9, close=100.2),
        Bar(high=101.0, low=100.2, close=100.9),
    ]
    r = simulate_tp_sl(bars, 100.0, "bullish", tp=0.008, sl=0.05, max_hold_bars=2)
    assert r.reason == "time" and r.bars_held == 2


def test_degenerate_inputs():
    assert simulate_tp_sl([], 100.0, "bullish", tp=0.01, sl=0.01, max_hold_bars=5).reason == "time"
    assert simulate_tp_sl([Bar(1, 1, 1)], 100.0, "neutral", tp=0.01, sl=0.01, max_hold_bars=5).ret == 0.0


from intelligence.tp_sl import simulate_trailing  # noqa: E402


def test_trailing_exits_on_retrace_from_peak():
    # bar1: peak +1.0% (high 101), low 100.8 → only 0.2% retrace, no exit.
    # bar2: low 100.4 → 0.6% retrace from the 1.0% peak ≥ trail 0.5% → exit.
    bars = [Bar(high=101.0, low=100.8, close=100.9), Bar(high=100.9, low=100.4, close=100.5)]
    r = simulate_trailing(bars, 100.0, "bullish", trail=0.005, max_hold_bars=10)
    assert r.reason == "trail"
    assert abs(r.ret - 0.005) < 1e-9 and r.bars_held == 2  # peak 1.0% - trail 0.5%


def test_trailing_time_exit_when_never_retraces():
    bars = [Bar(high=100.3, low=100.0, close=100.2), Bar(high=100.6, low=100.25, close=100.5)]
    r = simulate_trailing(bars, 100.0, "bullish", trail=0.02, max_hold_bars=10)
    assert r.reason == "time" and r.ret == (100.5 - 100.0) / 100.0


def test_trailing_arm_delays_activation():
    # bar1: peak +0.3% (<arm 0.5%) then dips to -0.5% — trailing NOT armed, so the dip
    # is ignored (an unarmed trail would have exited here). bar2 peaks +1.0% (arms) with
    # low 100.9 → only 0.1% retrace < trail 0.2% → time exit. Proves arm suppressed bar1.
    bars = [Bar(high=100.3, low=99.5, close=100.0), Bar(high=101.0, low=100.9, close=100.95)]
    r = simulate_trailing(bars, 100.0, "bullish", trail=0.002, max_hold_bars=10, arm=0.005)
    assert r.reason == "time"


def test_trailing_short_mirrors():
    # bearish: favorable is price DOWN. bar1 low 99 → peak +1%. bar2 high 99.6 → retrace 0.6%
    bars = [Bar(high=100.1, low=99.0, close=99.2), Bar(high=99.6, low=99.1, close=99.5)]
    r = simulate_trailing(bars, 100.0, "bearish", trail=0.005, max_hold_bars=10)
    assert r.reason == "trail" and abs(r.ret - 0.005) < 1e-9
