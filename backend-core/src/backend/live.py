"""Wiring for the live pipeline.

Builds the Anthropic client from ``settings.anthropic_api_key`` and threads it into
the interpreter explicitly — so a key placed only in ``.env`` works for both the
running service and ``python -m backend.ingest_once`` (the bare ``anthropic.Anthropic()``
default only reads the ambient ``ANTHROPIC_API_KEY`` env var).
"""

from __future__ import annotations

from typing import Optional


def build_anthropic_client(settings):
    import anthropic

    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def build_interpret_fn(settings, *, client=None):
    """Pick the interpreter backend. ``claude_code`` runs through the Claude Code
    CLI (subscription, no API key); ``api`` uses the paid Anthropic API."""
    if settings.interpreter == "claude_code":
        from intelligence.interpreter_cli import interpret_via_claude_code

        return lambda news: interpret_via_claude_code(
            news, model=settings.live_model, claude_bin=settings.claude_bin
        )

    from intelligence.interpreter import interpret

    client = client or build_anthropic_client(settings)
    return lambda news: interpret(news, model=settings.live_model, client=client)


def build_orchestrator(
    settings,
    repo,
    *,
    broadcaster=None,
    schedule_confirmation: bool = True,
    client=None,
):
    from intelligence.config import load_policy
    from intelligence.embeddings import get_embedder
    from intelligence.prefilter import NewsPreFilter

    from .adapters.price import make_price_feed
    from .analog import AnalogEnricher
    from .fsm.orchestrator import Orchestrator

    policy = load_policy(settings.policy_path)
    embedder = get_embedder(settings.embedding_backend, dim=settings.embedding_dim)
    # Gate the (expensive) interpreter: only candidate headlines reach the LLM, so
    # the firehose can't exhaust the plan quota. Recall-oriented; tunable.
    prefilter = NewsPreFilter()
    return Orchestrator(
        repo,
        make_price_feed(settings),
        policy,
        interpret_fn=build_interpret_fn(settings, client=client),
        analog_fn=AnalogEnricher(repo, embedder).enrich,
        broadcaster=broadcaster,
        poll_interval=settings.news_poll_interval_s,
        schedule_confirmation=schedule_confirmation,
        prefilter=prefilter.check,
    )


def build_strategy_exit(settings, repo, *, broadcaster=None):
    """Dry-run executor for the validated strategy (policy/exploit-strategy.yaml).
    Runs BESIDE the FSM — the live loop's behaviour is unchanged."""
    from .adapters.price import make_price_feed
    from .fsm.strategy_exit import StrategyExitFiller

    return StrategyExitFiller(repo, make_price_feed(settings), broadcaster=broadcaster)


def build_backfiller(settings, repo, *, broadcaster=None):
    from intelligence.embeddings import get_embedder

    from .adapters.price import make_price_feed
    from .fsm.backfill import OutcomeBackfiller

    embedder = get_embedder(settings.embedding_backend, dim=settings.embedding_dim)
    return OutcomeBackfiller(
        repo, make_price_feed(settings), embedder, broadcaster=broadcaster
    )
