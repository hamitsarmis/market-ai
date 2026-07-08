"""Backtest harness — the PRIORITY module: does the interpretation have edge?

For each historical news item: interpret it, compute forward returns from price,
and (for signals that pass the policy trigger) simulate the confirmation window.
Two strategies are reported and compared:

* **raw bias** — enter at the news time on every triggered signal,
* **confirmed** — enter only when the confirmation criteria fire, at the
  confirmation price.

Output is CONTRACT §9 ``BacktestReport`` (overall + per event_type ``Metrics``).
Run it: ``python -m intelligence.backtest --synthetic`` (offline demo) or
``python -m intelligence.backtest --news news.csv --price klines.csv`` (real).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional, Sequence
from uuid import uuid4

from .config import DEFAULT_BACKTEST_MODEL, PolicyConfig, load_policy
from .confirmation import passes_trigger, simulate_confirmation
from .contracts import BacktestReport, InterpretedSignal, Metrics, NewsEvent
from .loaders import load_news_csv
from .metrics import ReturnRecord, compute_metrics, group_metrics
from .prices import PriceStore
from .returns import apply_direction, forward_returns

InterpretFn = Callable[[NewsEvent], InterpretedSignal]

logger = logging.getLogger("intelligence.backtest")


@dataclass
class BacktestResult:
    """Full result: the two reports plus pipeline counts (what got filtered)."""

    raw_report: BacktestReport
    confirmed_report: BacktestReport
    n_events: int
    n_triggered: int
    n_confirmed: int
    n_skipped_no_price: int
    # Time span the news dataset covers (min/max event time); None if unknown.
    dataset_start: Optional[datetime] = None
    dataset_end: Optional[datetime] = None


def _default_interpret_fn(model: Optional[str]) -> InterpretFn:
    from .interpreter import interpret

    chosen = model or DEFAULT_BACKTEST_MODEL
    return lambda news: interpret(news, model=chosen)


def _ensure_news(news) -> list[NewsEvent]:
    if isinstance(news, (str, bytes)):
        return load_news_csv(news)  # type: ignore[arg-type]
    return list(news)


def _ensure_store(prices) -> PriceStore:
    if isinstance(prices, (str, bytes)):
        return PriceStore.from_csv(prices)  # type: ignore[arg-type]
    return prices


def _triggers(signal: InterpretedSignal, policy: PolicyConfig) -> bool:
    return passes_trigger(signal.direction, signal.confidence, signal.event_type, policy)


def run_backtest_full(
    news,
    prices,
    *,
    params: Optional[dict] = None,
    interpret_fn: Optional[InterpretFn] = None,
) -> BacktestResult:
    params = dict(params or {})
    policy: PolicyConfig = params.get("policy") or load_policy(params.get("policy_path"))
    primary_horizon: str = params.get("primary_horizon", "1h")
    interpret_fn = interpret_fn or _default_interpret_fn(params.get("model"))

    news_list = _ensure_news(news)
    store = _ensure_store(prices)

    raw_records: list[ReturnRecord] = []
    confirmed_records: list[ReturnRecord] = []
    n_triggered = n_confirmed = n_skipped = 0

    for event in news_list:
        try:
            signal = interpret_fn(event)
        except Exception as exc:  # one bad item shouldn't kill a long real run
            logger.warning("interpret failed for %s: %s", event.id, exc)
            continue
        series = store.get(signal.instrument)
        if series is None:
            n_skipped += 1
            continue
        if not _triggers(signal, policy):
            continue

        n_triggered += 1
        t0 = event.published_at or event.received_at
        raw_adj = apply_direction(forward_returns(series, t0), signal.direction)
        raw_records.append(
            ReturnRecord(signal.confidence, raw_adj, signal.event_type)
        )

        confirmation = simulate_confirmation(series, t0, signal.direction, policy)
        if confirmation.confirmed and confirmation.confirmed_at is not None:
            n_confirmed += 1
            conf_adj = apply_direction(
                forward_returns(series, confirmation.confirmed_at), signal.direction
            )
            confirmed_records.append(
                ReturnRecord(signal.confidence, conf_adj, signal.event_type)
            )

    event_times = [
        t for t in ((e.published_at or e.received_at) for e in news_list) if t is not None
    ]
    dataset_start = min(event_times) if event_times else None
    dataset_end = max(event_times) if event_times else None

    run_id = uuid4()
    raw_report = BacktestReport(
        run_id=run_id,
        by_event_type=group_metrics(raw_records, primary_horizon=primary_horizon),
        overall=compute_metrics(raw_records, primary_horizon=primary_horizon),
    )
    confirmed_report = BacktestReport(
        run_id=run_id,
        by_event_type=group_metrics(confirmed_records, primary_horizon=primary_horizon),
        overall=compute_metrics(confirmed_records, primary_horizon=primary_horizon),
    )
    return BacktestResult(
        raw_report=raw_report,
        confirmed_report=confirmed_report,
        n_events=len(news_list),
        n_triggered=n_triggered,
        n_confirmed=n_confirmed,
        n_skipped_no_price=n_skipped,
        dataset_start=dataset_start,
        dataset_end=dataset_end,
    )


def run_backtest(
    news_csv, price_csv, params: Optional[dict] = None, *, interpret_fn=None
) -> BacktestReport:
    """CONTRACT-signature entry point. Returns the raw-bias BacktestReport (the
    headline 'is there edge in the interpretation' answer)."""
    return run_backtest_full(
        news_csv, price_csv, params=params, interpret_fn=interpret_fn
    ).raw_report


# --- pretty printing --------------------------------------------------------
def _fmt_metrics(m: Metrics) -> str:
    horizons = ["5m", "15m", "1h", "4h"]
    mr = "  ".join(f"{h}:{m.mean_return.get(h, 0.0) * 100:+.2f}%" for h in horizons)
    hr = "  ".join(f"{h}:{m.hit_rate.get(h, 0.0) * 100:4.0f}%" for h in horizons)
    pf = "  ".join(f"{h}:{m.profit_factor.get(h, 0.0):.2f}" for h in horizons)
    dd = "  ".join(f"{h}:{m.max_drawdown.get(h, 0.0) * 100:5.1f}%" for h in horizons)
    sh = "  ".join(f"{h}:{m.sharpe_ratio.get(h, 0.0):+.2f}" for h in horizons)
    return (
        f"    n={m.sample_size}  corr(conf,ret)={m.confidence_return_corr:+.2f}\n"
        f"    mean   {mr}\n"
        f"    hit    {hr}\n"
        f"    PF     {pf}\n"
        f"    maxDD  {dd}\n"
        f"    Sharpe {sh}"
    )


def format_result(result: BacktestResult) -> str:
    lines = [
        "=" * 64,
        "BACKTEST REPORT",
        "=" * 64,
        f"events={result.n_events}  triggered={result.n_triggered}  "
        f"confirmed={result.n_confirmed}  skipped(no price)={result.n_skipped_no_price}",
        "",
        "RAW BIAS (enter at news time, all triggered signals):",
        _fmt_metrics(result.raw_report.overall),
        "",
        "CONFIRMED (enter only on confirmation):",
        _fmt_metrics(result.confirmed_report.overall),
        "",
        "RAW BIAS by event_type:",
    ]
    for et, m in sorted(result.raw_report.by_event_type.items()):
        lines.append(f"  [{et}]")
        lines.append(_fmt_metrics(m))
    # The confirmed subset per event_type is where a focused strategy lives (e.g.
    # "confirmed exploit @ 5m"); surface its sample size so a tiny-n edge isn't
    # mistaken for a real one.
    if result.confirmed_report.by_event_type:
        lines.append("")
        lines.append("CONFIRMED by event_type:")
        for et, m in sorted(result.confirmed_report.by_event_type.items()):
            lines.append(f"  [{et}]")
            lines.append(_fmt_metrics(m))
    lines.append("=" * 64)
    return "\n".join(lines)


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m intelligence.backtest",
        description="Measure edge: interpret historical news vs. realized returns.",
    )
    p.add_argument("--news", help="news CSV path")
    p.add_argument("--price", help="price (klines) CSV path")
    p.add_argument("--policy", help="confirmation-policy.yaml (default: auto-locate)")
    p.add_argument("--model", default=DEFAULT_BACKTEST_MODEL, help="interpreter model")
    p.add_argument("--primary-horizon", default="1h", choices=["5m", "15m", "1h", "4h"])
    p.add_argument("--synthetic", action="store_true", help="run the offline demo")
    p.add_argument("--n-events", type=int, default=24, help="synthetic event count")
    p.add_argument("--seed", type=int, default=7, help="synthetic seed")
    p.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    interpret_fn = None

    if args.synthetic:
        from .synthetic import make_synthetic_dataset, synthetic_interpret_fn

        news, store, _ = make_synthetic_dataset(n_events=args.n_events, seed=args.seed)
        interpret_fn = synthetic_interpret_fn
    else:
        if not args.news or not args.price:
            print("error: --news and --price are required (or use --synthetic)", file=sys.stderr)
            return 2
        news, store = args.news, args.price

    params = {
        "policy_path": args.policy,
        "model": args.model,
        "primary_horizon": args.primary_horizon,
    }
    result = run_backtest_full(news, store, params=params, interpret_fn=interpret_fn)

    if args.json:
        payload = {
            "counts": {
                "events": result.n_events,
                "triggered": result.n_triggered,
                "confirmed": result.n_confirmed,
                "skipped_no_price": result.n_skipped_no_price,
            },
            "raw_bias": result.raw_report.model_dump(mode="json"),
            "confirmed": result.confirmed_report.model_dump(mode="json"),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(format_result(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
