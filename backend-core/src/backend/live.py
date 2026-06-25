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
    from intelligence.interpreter import interpret

    from .adapters.price import make_price_feed
    from .analog import AnalogEnricher
    from .fsm.orchestrator import Orchestrator

    client = client or build_anthropic_client(settings)
    policy = load_policy(settings.policy_path)
    embedder = get_embedder(settings.embedding_backend, dim=settings.embedding_dim)
    return Orchestrator(
        repo,
        make_price_feed(settings),
        policy,
        interpret_fn=lambda news: interpret(news, model=settings.live_model, client=client),
        analog_fn=AnalogEnricher(repo, embedder).enrich,
        broadcaster=broadcaster,
        poll_interval=settings.news_poll_interval_s,
        schedule_confirmation=schedule_confirmation,
    )


def build_backfiller(settings, repo):
    from intelligence.embeddings import get_embedder

    from .adapters.price import make_price_feed
    from .fsm.backfill import OutcomeBackfiller

    embedder = get_embedder(settings.embedding_backend, dim=settings.embedding_dim)
    return OutcomeBackfiller(repo, make_price_feed(settings), embedder)
