"""Run an intelligence backtest and persist it so the API/UI surface it (CONTRACT §9).

The backtest logic lives in `intelligence`; this thin command runs it and stores the
run + report in Postgres (backend owns persistence). Runnable inside the backend
image, exactly as the spec wants:

    docker compose run --rm backend python -m backend.backtest --synthetic
    docker compose run --rm backend python -m backend.backtest --news n.csv --price k.csv
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone

from intelligence.backtest import BacktestResult, format_result, run_backtest_full
from intelligence.config import DEFAULT_BACKTEST_MODEL, PolicyConfig, load_policy
from intelligence.contracts import BacktestReport, BacktestRun

from .db.base import dispose_engine
from .db.repositories import Repository, SqlAlchemyRepository


def build_run(
    result: BacktestResult,
    *,
    model: str,
    primary_horizon: str,
    policy: PolicyConfig,
    dataset_ref: str,
) -> tuple[BacktestRun, BacktestReport]:
    """The persisted report is the raw-bias one (the headline edge measure); the
    confirmed-strategy summary and pipeline counts ride along in `params`."""
    report = result.raw_report
    run = BacktestRun(
        id=report.run_id,
        created_at=datetime.now(timezone.utc),
        dataset_ref=dataset_ref,
        params={
            "strategy": "raw_bias",
            "model": model,
            "primary_horizon": primary_horizon,
            "policy": policy.model_dump(),
            "dataset_start": result.dataset_start.isoformat() if result.dataset_start else None,
            "dataset_end": result.dataset_end.isoformat() if result.dataset_end else None,
            "counts": {
                "events": result.n_events,
                "triggered": result.n_triggered,
                "confirmed": result.n_confirmed,
                "skipped_no_price": result.n_skipped_no_price,
            },
            "confirmed_overall": result.confirmed_report.overall.model_dump(),
        },
    )
    return run, report


async def _persist_and_dispose(repo: Repository, run: BacktestRun, report: BacktestReport) -> None:
    try:
        await repo.save_backtest(run, report)
    finally:
        await dispose_engine()


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m backend.backtest", description="Run a backtest and persist it."
    )
    p.add_argument("--news", help="news CSV (real run)")
    p.add_argument("--price", help="klines CSV (real run)")
    p.add_argument("--policy", help="confirmation-policy.yaml (default: auto-locate)")
    p.add_argument("--model", default=DEFAULT_BACKTEST_MODEL)
    p.add_argument("--primary-horizon", default="1h", choices=["5m", "15m", "1h", "4h"])
    p.add_argument("--synthetic", action="store_true", help="offline planted-edge demo")
    p.add_argument("--n-events", type=int, default=24)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--dataset-ref", help="label stored with the run")
    p.add_argument(
        "--limit", type=int, help="cap interpreted news items (cost control for real runs)"
    )
    p.add_argument(
        "--cache",
        help="JSON file caching interpretations by news id, so re-runs (more symbols, "
        "policy tweaks) don't re-pay for the LLM",
    )
    return p


def _caching_interpret_fn(model: str, cache_path: str):
    """Wrap the real interpreter with a JSON cache keyed by news id. Lets you re-run
    the same news window (different klines/policy) without re-paying for the LLM."""
    import json
    import os

    from intelligence.contracts import InterpretedSignal
    from intelligence.interpreter import interpret

    cache: dict = {}
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            cache = json.load(f)
    counter = {"new": 0}

    def save() -> None:
        with open(cache_path, "w") as f:
            json.dump(cache, f)

    def fn(news):
        hit = cache.get(news.id)
        if hit is not None:
            return InterpretedSignal(**hit)
        signal = interpret(news, model=model)
        cache[news.id] = signal.model_dump()
        counter["new"] += 1
        if counter["new"] % 50 == 0:  # periodic save so a crash doesn't lose work
            save()
        return signal

    return fn, save, len(cache)


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)

    interpret_fn = None
    if args.synthetic:
        from intelligence.synthetic import make_synthetic_dataset, synthetic_interpret_fn

        news, store, _ = make_synthetic_dataset(n_events=args.n_events, seed=args.seed)
        interpret_fn = synthetic_interpret_fn
        dataset_ref = args.dataset_ref or f"synthetic:n={args.n_events},seed={args.seed}"
    else:
        if not args.news or not args.price:
            print("error: --news and --price are required (or --synthetic)", file=sys.stderr)
            return 2
        news, store = args.news, args.price
        dataset_ref = args.dataset_ref or f"{args.news} + {args.price}"

    if args.limit is not None:
        from intelligence.loaders import load_news_csv

        news = load_news_csv(news) if isinstance(news, str) else news
        news = list(news)[: args.limit]
        dataset_ref += f" (limit {args.limit})"

    cache_save = None
    if interpret_fn is None and args.cache:
        interpret_fn, cache_save, n_cached = _caching_interpret_fn(args.model, args.cache)
        print(f"interpretation cache {args.cache}: {n_cached} cached at start")

    policy = load_policy(args.policy)
    result = run_backtest_full(
        news,
        store,
        params={"policy": policy, "model": args.model, "primary_horizon": args.primary_horizon},
        interpret_fn=interpret_fn,
    )
    if cache_save is not None:
        cache_save()
    run, report = build_run(
        result,
        model=args.model,
        primary_horizon=args.primary_horizon,
        policy=policy,
        dataset_ref=dataset_ref,
    )

    asyncio.run(_persist_and_dispose(SqlAlchemyRepository(), run, report))
    print(format_result(result))
    print(f"\nstored backtest run {run.id}  ({dataset_ref})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
