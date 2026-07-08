"""API schemas — the single source is ``intelligence.contracts``.

backend-core depends on ``intelligence`` (lower layer), so the Pydantic models live
there and are re-exported here for FastAPI to generate OpenAPI from. CONTRACT §11's
literal wording ("defined in backend-core") can't be followed without an upward
dependency from intelligence → backend; this is the layering-correct reading of the
same intent (one source, no hand-copied shapes). Flagged as a proposed §11
clarification — CONTRACT.md is left untouched.

Only transport-only models (WS envelopes, health) are defined here.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from intelligence.config import StrategyConfig  # noqa: F401  (re-exported API shape)
from intelligence.contracts import (  # noqa: F401  (re-exported as the API shapes)
    AnalogStats,
    BacktestReport,
    BacktestRun,
    ConfirmationResult,
    Direction,
    EventType,
    InterpretedSignal,
    Metrics,
    NewsEvent,
    Signal,
    SignalState,
)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class SignalCreatedMessage(BaseModel):
    """WS message (CONTRACT §8)."""

    type: Literal["signal.created"] = "signal.created"
    signal: Signal


class SignalUpdatedMessage(BaseModel):
    """WS message (CONTRACT §8) — includes state changes."""

    type: Literal["signal.updated"] = "signal.updated"
    signal: Signal


__all__ = [
    "NewsEvent",
    "InterpretedSignal",
    "AnalogStats",
    "ConfirmationResult",
    "Signal",
    "SignalState",
    "Direction",
    "EventType",
    "Metrics",
    "BacktestRun",
    "BacktestReport",
    "HealthResponse",
    "SignalCreatedMessage",
    "SignalUpdatedMessage",
]
