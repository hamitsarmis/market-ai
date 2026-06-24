"""Market AI — intelligence library.

Three responsibilities (see ``intelligence/CLAUDE.md``):

* ``interpreter`` — turn a :class:`~intelligence.contracts.NewsEvent` into a flat
  :class:`~intelligence.contracts.InterpretedSignal` via the Anthropic SDK.
* ``enrichment`` — pgvector analog retrieval → :class:`~intelligence.contracts.AnalogStats`.
* ``backtest`` — offline harness that measures edge and seeds the analog store.

This is a *pure library*: no FastAPI, no WebSocket. The DB connection is owned by
the caller (backend-core) and passed in.
"""

from .backtest import BacktestResult, run_backtest, run_backtest_full
from .config import (
    DEFAULT_BACKTEST_MODEL,
    DEFAULT_LIVE_MODEL,
    PolicyConfig,
    load_policy,
)
from .contracts import (
    AnalogStats,
    BacktestReport,
    BacktestRun,
    ConfirmationResult,
    InterpretedSignal,
    Metrics,
    NewsEvent,
    Signal,
)
from .embeddings import Embedder, StubEmbedder, get_embedder
from .enrichment import enrich, seed_store
from .interpreter import interpret

__version__ = "0.1.0"

__all__ = [
    "__version__",
    # contracts
    "NewsEvent",
    "InterpretedSignal",
    "AnalogStats",
    "Signal",
    "ConfirmationResult",
    "Metrics",
    "BacktestRun",
    "BacktestReport",
    # config
    "load_policy",
    "PolicyConfig",
    "DEFAULT_LIVE_MODEL",
    "DEFAULT_BACKTEST_MODEL",
    # core API
    "interpret",
    "enrich",
    "seed_store",
    "run_backtest",
    "run_backtest_full",
    "BacktestResult",
    # embeddings
    "Embedder",
    "StubEmbedder",
    "get_embedder",
]
