"""End-to-end smoke test: synthetic dataset + perfect interpreter shows edge."""

from intelligence.backtest import run_backtest, run_backtest_full
from intelligence.contracts import BacktestReport
from intelligence.synthetic import make_synthetic_dataset, synthetic_interpret_fn


def test_synthetic_pipeline_runs_end_to_end_and_shows_edge():
    news, store, _ = make_synthetic_dataset(n_events=24, seed=7)
    result = run_backtest_full(news, store, interpret_fn=synthetic_interpret_fn)

    # Pipeline counts: some events filtered (listing / neutral), some confirm.
    assert result.n_events == 24
    assert 0 < result.n_triggered < 24
    assert result.n_confirmed >= 1
    assert result.raw_report.overall.sample_size == result.n_triggered

    # A planted positive edge must show through.
    overall = result.raw_report.overall
    assert overall.mean_return["1h"] > 0
    assert overall.hit_rate["1h"] > 0.5
    assert overall.confidence_return_corr > 0
    assert result.confirmed_report.overall.mean_return["1h"] > 0


def test_run_backtest_returns_contract_report():
    news, store, _ = make_synthetic_dataset(n_events=12, seed=3)
    report = run_backtest(
        news, store, params={"primary_horizon": "1h"}, interpret_fn=synthetic_interpret_fn
    )
    assert isinstance(report, BacktestReport)
    assert report.overall.sample_size > 0
