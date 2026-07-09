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
from .api.routes_strategy import router as strategy_router
from .api.ws import ConnectionManager
from .api.ws import router as ws_router
from .db.base import dispose_engine
from .db.repositories import SqlAlchemyRepository
from .settings import Settings, get_settings

logger = logging.getLogger("backend.main")


def _configure_logging(level: str) -> None:
    """Make the app + intelligence loggers visible at the configured level.

    Without this the root logger defaults to WARNING and the live-loop INFO lines
    (ingestion started, prefilter summaries, interpretations) are swallowed.
    """
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for name in ("backend", "intelligence"):
        logging.getLogger(name).setLevel(level.upper())
    # keep the per-request HTTP client chatter out of the way
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


async def _safe_recover(orchestrator) -> None:
    try:
        await orchestrator.recover_pending()
    except Exception:
        logger.exception("pending-confirmation recovery failed")


async def _start_ingestion(app: FastAPI, settings: Settings) -> None:
    # The claude_code interpreter uses the Claude Code subscription (no API key);
    # only the "api" backend needs ANTHROPIC_API_KEY.
    if settings.interpreter != "claude_code" and not settings.anthropic_api_key:
        logger.warning("ENABLE_INGESTION set but ANTHROPIC_API_KEY missing; ingestion disabled")
        return
    from .adapters.news import make_news_source
    from .live import build_backfiller, build_orchestrator, build_strategy_exit

    orchestrator = build_orchestrator(
        settings, app.state.repo, broadcaster=app.state.manager.publish
    )
    backfiller = build_backfiller(settings, app.state.repo, broadcaster=app.state.manager.publish)
    strategy_exit = build_strategy_exit(
        settings, app.state.repo, broadcaster=app.state.manager.publish
    )

    app.state.orchestrator = orchestrator
    # A restart kills in-memory confirmation watchers; settle whatever they left behind
    # before taking new news (best-effort — never block ingestion on it).
    app.state.recover_task = asyncio.create_task(_safe_recover(orchestrator))
    app.state.ingest_task = asyncio.create_task(orchestrator.run(make_news_source(settings)))
    app.state.backfill_task = asyncio.create_task(backfiller.run())
    # Dry-run strategy exits, recorded beside the FSM (does not change live behaviour).
    app.state.strategy_task = asyncio.create_task(strategy_exit.run())
    logger.info(
        "ingestion started (interpreter=%s, news_source_mode=%s, embedder=%s)",
        settings.interpreter,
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
    app.state.recover_task = None
    app.state.strategy_task = None
    app.state.backfill_task = None

    if settings.enable_ingestion:
        await _start_ingestion(app, settings)

    try:
        yield
    finally:
        if app.state.orchestrator is not None:
            await app.state.orchestrator.aclose()
        for task in (app.state.ingest_task, app.state.backfill_task,
                     app.state.recover_task, app.state.strategy_task):
            if task is not None:
                task.cancel()
        await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    _configure_logging(settings.log_level)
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
    app.include_router(strategy_router)
    app.include_router(ws_router)
    return app


app = create_app()
