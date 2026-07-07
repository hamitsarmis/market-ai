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
    p.add_argument(
        "--from-db",
        action="store_true",
        help="reuse interpretations ALREADY produced by the live pipeline (signals + "
        "backfilled outcomes in Postgres) — measures edge with ZERO LLM calls",
    )
    p.add_argument("--since", help="from-db: only signals created at/after this ISO time")
    p.add_argument("--until", help="from-db: only signals created at/before this ISO time")
    p.add_argument("--instrument", help="from-db: restrict to one instrument (e.g. BTCUSDT)")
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


def _parse_dt(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _run_from_db(
    *, since, until, instrument, policy: PolicyConfig, primary_horizon: str, dataset_ref: str
) -> tuple[BacktestResult, BacktestRun]:
    """Backtest over interpretations the LIVE pipeline already produced and stored.

    Reads signals (their stored event_type/direction/confidence and the backfilled
    forward-return ``outcome``) from Postgres, applies the same trigger + metrics
    code as the CSV backtest, and persists a run — with NO LLM calls and no price
    re-fetch. This is how today's live-categorized news is backtested for free.
    """
    from uuid import uuid4

    from intelligence.confirmation import passes_trigger
    from intelligence.contracts import RETURN_HORIZONS
    from intelligence.metrics import ReturnRecord, compute_metrics, group_metrics
    from intelligence.returns import apply_direction

    repo = SqlAlchemyRepository()
    try:
        signals = await repo.list_signals(instrument=instrument, limit=10_000_000)

        raw: list = []
        confirmed: list = []
        times: list = []
        n_events = n_triggered = n_confirmed = n_no_outcome = 0
        for s in signals:
            if since and s.created_at < since:
                continue
            if until and s.created_at > until:
                continue
            n_events += 1
            if not passes_trigger(s.direction, s.confidence, s.event_type, policy):
                continue
            n_triggered += 1
            outcome = s.outcome or {}
            rets = {h: outcome.get(h) for h in RETURN_HORIZONS}
            if not any(isinstance(v, (int, float)) for v in rets.values()):
                n_no_outcome += 1  # too recent (deadline not passed) or no price data
                continue
            adj = apply_direction(rets, s.direction)
            raw.append(ReturnRecord(s.confidence, adj, s.event_type))
            times.append(s.created_at)
            if s.state == "TRADE_SIGNAL":  # live-confirmed subset
                n_confirmed += 1
                confirmed.append(ReturnRecord(s.confidence, adj, s.event_type))

        run_id = uuid4()
        raw_report = BacktestReport(
            run_id=run_id,
            by_event_type=group_metrics(raw, primary_horizon=primary_horizon),
            overall=compute_metrics(raw, primary_horizon=primary_horizon),
        )
        confirmed_report = BacktestReport(
            run_id=run_id,
            by_event_type=group_metrics(confirmed, primary_horizon=primary_horizon),
            overall=compute_metrics(confirmed, primary_horizon=primary_horizon),
        )
        result = BacktestResult(
            raw_report=raw_report,
            confirmed_report=confirmed_report,
            n_events=n_events,
            n_triggered=n_triggered,
            n_confirmed=n_confirmed,
            n_skipped_no_price=n_no_outcome,
            dataset_start=min(times) if times else None,
            dataset_end=max(times) if times else None,
        )
        run, report = build_run(
            result,
            model="from_db (stored interpretations, 0 LLM calls)",
            primary_horizon=primary_horizon,
            policy=policy,
            dataset_ref=dataset_ref,
        )
        await repo.save_backtest(run, report)
        return result, run
    finally:
        await dispose_engine()


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)

    if args.from_db:
        policy = load_policy(args.policy)
        since = _parse_dt(args.since) if args.since else None
        until = _parse_dt(args.until) if args.until else None
        label = args.dataset_ref or (
            f"db: {args.since or 'start'}..{args.until or 'now'}"
            + (f" [{args.instrument}]" if args.instrument else "")
        )
        result, run = asyncio.run(
            _run_from_db(
                since=since,
                until=until,
                instrument=args.instrument,
                policy=policy,
                primary_horizon=args.primary_horizon,
                dataset_ref=label,
            )
        )
        print(format_result(result))
        print(f"\nstored backtest run {run.id}  ({label})")
        print("↳ 0 LLM calls — reused interpretations already stored by the live pipeline")
        return 0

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
