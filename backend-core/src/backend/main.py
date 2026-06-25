"""FastAPI application: REST (§7) + WebSocket (§8). OpenAPI is auto-generated.

On startup the optional live pipeline (news → FSM → confirmation, plus the outcome
backfiller) starts when ENABLE_INGESTION is set and an ANTHROPIC_API_KEY is present.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.health import router as health_router
from .api.routes_backtest import router as backtest_router
from .api.routes_signals import router as signals_router
from .api.ws import ConnectionManager
from .api.ws import router as ws_router
from .db.base import dispose_engine
from .db.repositories import SqlAlchemyRepository
from .settings import Settings, get_settings

logger = logging.getLogger("backend.main")


async def _start_ingestion(app: FastAPI, settings: Settings) -> None:
    if not settings.anthropic_api_key:
        logger.warning("ENABLE_INGESTION set but ANTHROPIC_API_KEY missing; ingestion disabled")
        return
    from intelligence.config import load_policy
    from intelligence.embeddings import get_embedder
    from intelligence.interpreter import interpret

    from .adapters.news import make_news_source
    from .adapters.price import make_price_feed
    from .analog import AnalogEnricher
    from .fsm.backfill import OutcomeBackfiller
    from .fsm.orchestrator import Orchestrator

    policy = load_policy(settings.policy_path)
    price_feed = make_price_feed(settings)
    embedder = get_embedder(settings.embedding_backend, dim=settings.embedding_dim)

    orchestrator = Orchestrator(
        app.state.repo,
        price_feed,
        policy,
        interpret_fn=lambda news: interpret(news, model=settings.live_model),
        analog_fn=AnalogEnricher(app.state.repo, embedder).enrich,
        broadcaster=app.state.manager.publish,
        poll_interval=settings.news_poll_interval_s,
    )
    backfiller = OutcomeBackfiller(app.state.repo, price_feed, embedder)

    app.state.orchestrator = orchestrator
    app.state.ingest_task = asyncio.create_task(orchestrator.run(make_news_source(settings)))
    app.state.backfill_task = asyncio.create_task(backfiller.run())
    logger.info(
        "ingestion started (news_source_mode=%s, embedder=%s)",
        settings.news_source_mode,
        settings.embedding_backend,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.settings = settings
    app.state.manager = ConnectionManager()
    app.state.repo = SqlAlchemyRepository()
    app.state.orchestrator = None
    app.state.ingest_task = None
    app.state.backfill_task = None

    if settings.enable_ingestion:
        await _start_ingestion(app, settings)

    try:
        yield
    finally:
        if app.state.orchestrator is not None:
            await app.state.orchestrator.aclose()
        for task in (app.state.ingest_task, app.state.backfill_task):
            if task is not None:
                task.cancel()
        await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Market AI — backend-core", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )
    app.include_router(health_router)
    app.include_router(signals_router)
    app.include_router(backtest_router)
    app.include_router(ws_router)
    return app


app = create_app()
