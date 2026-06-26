import pytest

from intelligence.metrics import (
    ReturnRecord,
    compute_metrics,
    group_metrics,
    pearson_corr,
)


def test_pearson_corr_basic():
    assert pearson_corr([1, 2, 3], [2, 4, 6]) == pytest.approx(1.0)
    assert pearson_corr([1, 1, 1], [1, 2, 3]) == 0.0  # zero variance guard
    assert pearson_corr([1], [1]) == 0.0  # too few points


def test_compute_metrics_mean_hit_and_corr():
    records = [
        ReturnRecord(confidence=0.1, returns={"1h": -0.4}),
        ReturnRecord(confidence=0.5, returns={"1h": 0.0}),
        ReturnRecord(confidence=0.9, returns={"1h": 0.4}),
    ]
    m = compute_metrics(records)
    assert m.sample_size == 3
    assert m.mean_return["1h"] == pytest.approx(0.0)
    assert m.hit_rate["1h"] == pytest.approx(1 / 3)  # only +0.4 is positive
    assert m.confidence_return_corr == pytest.approx(1.0)


def test_profit_factor():
    records = [
        ReturnRecord(confidence=0.5, returns={"1h": 0.02}),
        ReturnRecord(confidence=0.5, returns={"1h": 0.04}),
        ReturnRecord(confidence=0.5, returns={"1h": -0.03}),
    ]
    # gross profit 0.06 / gross loss 0.03 = 2.0
    assert compute_metrics(records).profit_factor["1h"] == pytest.approx(2.0)
    # all winners, no losers -> sentinel 999.0 (not JSON-invalid inf)
    assert compute_metrics([ReturnRecord(0.5, {"1h": 0.01})]).profit_factor["1h"] == 999.0


def test_max_drawdown():
    # equity 1.0 -> 1.10 (peak) -> 0.88; drawdown = (1.10 - 0.88) / 1.10 = 0.20
    records = [ReturnRecord(0.5, {"1h": 0.10}), ReturnRecord(0.5, {"1h": -0.20})]
    assert compute_metrics(records).max_drawdown["1h"] == pytest.approx(0.20)
    # monotonic up -> no drawdown
    assert compute_metrics([ReturnRecord(0.5, {"1h": 0.05})]).max_drawdown["1h"] == 0.0


def test_sharpe_ratio():
    # returns 0.10/0.20/0.30 -> mean 0.20, sample std 0.10 -> Sharpe 2.0
    records = [ReturnRecord(0.5, {"1h": r}) for r in (0.10, 0.20, 0.30)]
    assert compute_metrics(records).sharpe_ratio["1h"] == pytest.approx(2.0)
    # zero dispersion -> 0.0 sentinel (Sharpe undefined)
    flat = [ReturnRecord(0.5, {"1h": 0.05}), ReturnRecord(0.5, {"1h": 0.05})]
    assert compute_metrics(flat).sharpe_ratio["1h"] == 0.0
    # single sample -> 0.0 (no dispersion estimate)
    assert compute_metrics([ReturnRecord(0.5, {"1h": 0.05})]).sharpe_ratio["1h"] == 0.0


def test_compute_metrics_skips_none_returns():
    records = [
        ReturnRecord(confidence=0.5, returns={"1h": None}),
        ReturnRecord(confidence=0.5, returns={"1h": 0.1}),
    ]
    m = compute_metrics(records)
    assert m.mean_return["1h"] == pytest.approx(0.1)


def test_group_metrics_splits_by_event_type():
    records = [
        ReturnRecord(confidence=0.5, returns={"1h": 0.1}, event_type="exploit"),
        ReturnRecord(confidence=0.5, returns={"1h": -0.1}, event_type="depeg"),
    ]
    g = group_metrics(records)
    assert set(g) == {"exploit", "depeg"}
    assert g["exploit"].mean_return["1h"] == pytest.approx(0.1)
