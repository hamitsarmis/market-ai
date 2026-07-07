"""Interpret ONE news item with the live model — a cheap key + interpreter check.

This is the first thing to run after putting a key in .env: it makes a single Haiku
call (the live model), so it's where any real-API interpreter bug surfaces cheaply,
before you flip ENABLE_INGESTION on for the full polling loop.

  python -m backend.ingest_once --headline "Fed delivers surprise 50bp cut"
  python -m backend.ingest_once --latest                       # newest Tree News item
  python -m backend.ingest_once --headline "..." --confirm      # also check live price confirmation
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone
from uuid import uuid4

from .settings import get_settings


def _news_from_headline(headline: str, symbols: list[str]):
    from intelligence.contracts import NewsEvent

    now = datetime.now(timezone.utc)
    return NewsEvent(
        id=f"manual-{uuid4().hex[:8]}",
        source="manual",
        received_at=now,
        published_at=now,
        title=headline,
        symbols=symbols,
    )


def _latest_tree_news(settings):
    from intelligence.datafeeds.treenews import fetch_history

    from .adapters.news import normalize_tree_item

    items = fetch_history(1, base_url=settings.tree_news_base_url)
    return normalize_tree_item(items[0]) if items else None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.ingest_once",
        description="Interpret one news item with the live model (cheap key + interpreter check).",
    )
    parser.add_argument("--headline", help="headline text to interpret")
    parser.add_argument("--latest", action="store_true", help="use the newest Tree News item")
    parser.add_argument("--symbols", default="", help="comma-separated source-tagged symbols")
    parser.add_argument(
        "--confirm", action="store_true", help="also simulate confirmation over live price"
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    if settings.interpreter == "api" and not settings.anthropic_api_key:
        print(
            "error: ANTHROPIC_API_KEY is not set. Put it in .env (gitignored) and retry, "
            "or set MARKET_AI_INTERPRETER=claude_code to use the Claude Code subscription.",
            file=sys.stderr,
        )
        return 2

    if args.latest:
        news = _latest_tree_news(settings)
        if news is None:
            print("error: could not fetch a news item from Tree News", file=sys.stderr)
            return 1
    elif args.headline:
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        news = _news_from_headline(args.headline, symbols)
    else:
        print("error: provide --headline '<text>' or --latest", file=sys.stderr)
        return 2

    from intelligence.config import load_policy
    from intelligence.confirmation import passes_trigger

    from .live import build_interpret_fn

    interpret_fn = build_interpret_fn(settings)
    print(f"news    : {news.title!r}")
    print(f"model   : {settings.live_model}  (interpreter={settings.interpreter})")

    started = time.perf_counter()
    interp = interpret_fn(news)
    latency_ms = (time.perf_counter() - started) * 1000.0

    print(f"latency : {latency_ms:.0f} ms")
    print("interpreted:")
    print(f"  impact      {interp.impact}")
    print(f"  event_type  {interp.event_type}")
    print(f"  instrument  {interp.instrument}")
    print(f"  direction   {interp.direction}")
    print(f"  confidence  {interp.confidence:.2f}")
    print(f"  horizon     {interp.horizon}")
    print(f"  rationale   {interp.rationale}")

    policy = load_policy(settings.policy_path)
    triggers = passes_trigger(interp.direction, interp.confidence, interp.event_type, policy)
    print(
        f"trigger : {'YES' if triggers else 'no'} "
        f"(min_confidence={policy.min_confidence}, tradable={policy.tradable_event_types})"
    )

    if triggers and args.confirm:
        import asyncio

        from intelligence.confirmation import simulate_confirmation

        from .adapters.price import make_price_feed

        feed = make_price_feed(settings)
        lookback = policy.pre_news_lookback_seconds + policy.window_seconds + 120
        t0 = news.published_at or news.received_at
        series = asyncio.run(feed.recent_series(interp.instrument, lookback))
        outcome = simulate_confirmation(series, t0, interp.direction, policy)
        detail = (
            f" @ {outcome.price_at_confirm} ({outcome.trigger})" if outcome.confirmed else ""
        )
        print(f"confirm : confirmed={outcome.confirmed}{detail}")

    print(f"\n✓ live interpreter ran end-to-end (interpreter={settings.interpreter}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
