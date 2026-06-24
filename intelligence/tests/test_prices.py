from conftest import build_series, ts


def test_price_at_covers_bar_and_out_of_range():
    s = build_series([100.0, 101.0, 102.0], interval_s=60)
    assert s.price_at(ts(0)) == 100.0
    assert s.price_at(ts(30)) == 100.0  # within bar 0
    assert s.price_at(ts(60)) == 101.0
    assert s.price_at(ts(-1)) is None  # before first bar
    assert s.price_at(ts(10_000)) is None  # well past last bar's span


def test_high_low_and_volume_between():
    s = build_series(
        [100.0, 101.0, 102.0],
        interval_s=60,
        highs=[100.5, 101.5, 102.5],
        lows=[99.5, 100.5, 101.5],
        volumes=[1.0, 3.0, 5.0],
    )
    hi, lo = s.high_low_between(ts(0), ts(120))
    assert hi == 102.5
    assert lo == 99.5
    assert s.mean_volume_between(ts(0), ts(120)) == 3.0


def test_momentum_sign():
    s = build_series([100.0, 101.0, 103.0], interval_s=60)
    # at bar 2 (t=120s), price 103 vs price 60s earlier (bar1=101) -> +2
    assert s.momentum(ts(120), 60) == 2.0


def test_iter_between_is_left_open_right_closed():
    s = build_series([100.0, 101.0, 102.0, 103.0], interval_s=60)
    rows = list(s.iter_between(ts(0), ts(120)))
    closes = [r[4] for r in rows]
    assert closes == [101.0, 102.0]  # bars at 60s and 120s, not the t=0 bar
