"""Pydantic models — the shapes from ``contract/CONTRACT.md``.

CONTRACT §11 names backend-core as the single source of these shapes. backend-core
does not exist yet (we build ``intelligence`` first, per the locked build order), so
the models live here for now and **mirror CONTRACT.md exactly**. When backend-core
is built, these should be promoted to a shared contract-types package that both
import — they must not drift into two hand-maintained copies. This is a flagged
reconciliation point, not a silent change to the contract.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

# --- String unions (CONTRACT §2, §4, §5) -----------------------------------
Impact = Literal["high", "medium", "low"]
EventType = Literal[
    "macro_regime", "exploit", "depeg", "regulation", "listing", "other"
]
Direction = Literal["bullish", "bearish", "neutral"]
Horizon = Literal["intraday", "swing"]
SignalState = Literal[
    "NEW", "ANALYZED", "PENDING_CONFIRMATION", "TRADE_SIGNAL", "EXPIRED"
]

# Forward-return horizons used by AnalogStats / Metrics (CONTRACT §3, §9). These
# are distinct from InterpretedSignal.horizon (intraday|swing). Order matters for
# stable dict/iteration.
RETURN_HORIZONS: tuple[str, ...] = ("5m", "15m", "1h", "4h")
HORIZON_SECONDS: dict[str, int] = {"5m": 300, "15m": 900, "1h": 3600, "4h": 14400}


# --- §1 NewsEvent -----------------------------------------------------------
class NewsEvent(BaseModel):
    """Normalized news, produced by a ``NewsSource`` adapter (CONTRACT §1)."""

    id: str
    source: str
    received_at: datetime
    published_at: Optional[datetime] = None
    title: str
    body: Optional[str] = None
    symbols: list[str] = Field(default_factory=list)
    url: Optional[str] = None
    raw: dict = Field(default_factory=dict)


# --- §2 InterpretedSignal (LLM structured output — keep FLAT) ----------------
class InterpretedSignal(BaseModel):
    """Exactly what the LLM returns (CONTRACT §2). No nested objects.

    ``extra="forbid"`` so any drift between this schema and the model's tool
    output surfaces loudly instead of being silently dropped.
    """

    model_config = ConfigDict(extra="forbid")

    impact: Impact
    event_type: EventType
    instrument: str
    direction: Direction
    confidence: float = Field(ge=0.0, le=1.0)
    horizon: Horizon
    rationale: str


# --- §3 AnalogStats ---------------------------------------------------------
class AnalogStats(BaseModel):
    """pgvector enrichment output (CONTRACT §3). ``sample_size`` is always set."""

    k: int
    sample_size: int
    mean_return: dict[str, float] = Field(default_factory=dict)
    hit_rate: dict[str, float] = Field(default_factory=dict)
    dispersion: dict[str, float] = Field(default_factory=dict)


# --- §6 ConfirmationResult --------------------------------------------------
class ConfirmationResult(BaseModel):
    confirmed: bool
    confirmed_at: Optional[datetime] = None
    trigger: Optional[str] = None
    price_at_signal: Optional[float] = None
    price_at_confirm: Optional[float] = None


# --- §4 Signal (full lifecycle record) --------------------------------------
class Signal(BaseModel):
    id: UUID
    news_event_id: str
    # Denormalized from the source NewsEvent for display (the dashboard card shows
    # the headline as a link). Populated on read/live; not stored on the signal row.
    title: str = ""
    url: Optional[str] = None
    instrument: str
    direction: Direction
    confidence: float
    event_type: EventType
    analog: Optional[AnalogStats] = None
    state: SignalState
    created_at: datetime
    updated_at: datetime
    confirm_deadline: Optional[datetime] = None
    confirmation: Optional[ConfirmationResult] = None
    outcome: Optional[dict] = None


# --- §9 Backtest types ------------------------------------------------------
class Metrics(BaseModel):
    sample_size: int
    mean_return: dict[str, float] = Field(default_factory=dict)
    hit_rate: dict[str, float] = Field(default_factory=dict)
    # horizon -> gross profit / gross loss (>1 profitable). Default keeps old
    # persisted reports loadable. Approved CONTRACT §9 extension.
    profit_factor: dict[str, float] = Field(default_factory=dict)
    # horizon -> max peak-to-trough drawdown of the equity curve (0..1).
    max_drawdown: dict[str, float] = Field(default_factory=dict)
    # horizon -> per-signal Sharpe (mean/std, rf=0, not annualized).
    sharpe_ratio: dict[str, float] = Field(default_factory=dict)
    confidence_return_corr: float = 0.0


class BacktestRun(BaseModel):
    id: UUID
    created_at: datetime
    params: dict
    dataset_ref: str


class BacktestReport(BaseModel):
    run_id: UUID
    by_event_type: dict[str, Metrics] = Field(default_factory=dict)
    overall: Metrics


# --- §10 event_embeddings row ----------------------------------------------
class EventEmbeddingRow(BaseModel):
    """One row of the ``event_embeddings`` table (CONTRACT §10).

    The backtest seed and live analog retrieval share this table — one pipeline.
    """

    id: UUID
    news_event_id: str
    embedding: list[float]
    instrument: str
    event_type: str
    fwd_return_5m: Optional[float] = None
    fwd_return_15m: Optional[float] = None
    fwd_return_1h: Optional[float] = None
    fwd_return_4h: Optional[float] = None
    occurred_at: datetime
