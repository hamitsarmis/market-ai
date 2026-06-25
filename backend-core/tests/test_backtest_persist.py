from uuid import uuid4

from intelligence.backtest import BacktestResult
from intelligence.config import load_policy
from intelligence.contracts import BacktestReport, Metrics

from backend.backtest import build_run
from backend.db.repositories import InMemoryRepository


def _result() -> BacktestResult:
    rid = uuid4()
    overall = Metrics(
        sample_size=10,
        mean_return={"1h": 0.01},
        hit_rate={"1h": 0.6},
        confidence_return_corr=0.3,
    )
    report = BacktestReport(run_id=rid, by_event_type={"exploit": overall}, overall=overall)
    return BacktestResult(
        raw_report=report,
        confirmed_report=report,
        n_events=20,
        n_triggered=10,
        n_confirmed=6,
        n_skipped_no_price=1,
    )


def test_build_run_links_ids_and_records_counts():
    res = _result()
    run, report = build_run(
        res, model="m", primary_horizon="1h", policy=load_policy(), dataset_ref="synthetic:test"
    )
    assert run.id == report.run_id == res.raw_report.run_id
    assert run.dataset_ref == "synthetic:test"
    assert run.params["strategy"] == "raw_bias"
    assert run.params["counts"]["triggered"] == 10
    assert run.params["counts"]["confirmed"] == 6


async def test_inmemory_save_and_read_backtest():
    repo = InMemoryRepository()
    run, report = build_run(
        _result(), model="m", primary_horizon="1h", policy=load_policy(), dataset_ref="ds"
    )
    await repo.save_backtest(run, report)

    runs = await repo.list_backtest_runs()
    assert len(runs) == 1 and runs[0].id == run.id

    got = await repo.get_backtest_report(run.id)
    assert got is not None
    assert got.overall.sample_size == 10
    assert got.by_event_type["exploit"].mean_return["1h"] == 0.01
