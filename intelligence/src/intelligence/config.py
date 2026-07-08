"""Configuration: confirmation-policy values + default model strings.

Both the live orchestrator and the backtest read the SAME policy file
(``policy/confirmation-policy.yaml``); values are never hardcoded in logic. Model
strings default here but are always overridable (call param or env) so we never
pin a model in the algorithm.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

# Default Anthropic models. Fast model for the live path, stronger model for offline
# backtest labeling. Override per-call (interpret(..., model=...)) or via env.
DEFAULT_LIVE_MODEL = os.environ.get("MARKET_AI_LIVE_MODEL", "claude-haiku-4-5-20251001")
DEFAULT_BACKTEST_MODEL = os.environ.get("MARKET_AI_BACKTEST_MODEL", "claude-sonnet-4-6")

# Interpreter backend: "api" calls the paid Anthropic API (anthropic SDK);
# "claude_code" shells out to the Claude Code CLI (`claude -p`), so interpretation
# is covered by the Claude Code subscription instead of per-API-call billing.
DEFAULT_INTERPRETER = os.environ.get("MARKET_AI_INTERPRETER", "api")
# Path/name of the Claude Code CLI used by the "claude_code" backend.
CLAUDE_CODE_BIN = os.environ.get("MARKET_AI_CLAUDE_BIN", "claude")

POLICY_FILENAME = "confirmation-policy.yaml"
STRATEGY_FILENAME = "exploit-strategy.yaml"


class PolicyConfig(BaseModel):
    """Validated confirmation-policy parameters (CONTRACT §5 structure is fixed;
    these tunable values live in policy/). Mirrors confirmation-policy.yaml."""

    min_confidence: float = Field(ge=0.0, le=1.0)
    tradable_event_types: list[str]
    window_seconds: int = Field(gt=0)
    pre_news_lookback_seconds: int = Field(gt=0)
    breakout_buffer_bps: float = Field(ge=0.0)
    momentum_lookback_seconds: int = Field(gt=0)
    volume_mult: float = Field(gt=0.0)


def _default_policy_path() -> Path:
    """Locate policy/confirmation-policy.yaml robustly (local dev or container).

    Order: MARKET_AI_POLICY_PATH env override → search upward from CWD and from
    this package for a ``policy/<filename>`` directory.
    """
    env = os.environ.get("MARKET_AI_POLICY_PATH")
    if env:
        return Path(env)

    seen: set[Path] = set()
    for base in (Path.cwd(), Path(__file__).resolve().parent):
        for parent in (base, *base.parents):
            candidate = parent / "policy" / POLICY_FILENAME
            if candidate in seen:
                continue
            seen.add(candidate)
            if candidate.is_file():
                return candidate

    raise FileNotFoundError(
        f"Could not locate policy/{POLICY_FILENAME}. Set MARKET_AI_POLICY_PATH "
        "to its absolute path."
    )


def load_policy(path: str | os.PathLike[str] | None = None) -> PolicyConfig:
    """Load and validate the confirmation policy from YAML."""
    resolved = Path(path) if path is not None else _default_policy_path()
    data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Policy file {resolved} did not parse to a mapping.")
    return PolicyConfig(**data)


class StrategyConfig(BaseModel):
    """Validated exploit-strategy parameters. Single source read by the backtest and
    surfaced to the dashboard via GET /strategy. Mirrors policy/exploit-strategy.yaml."""

    name: str
    event_type: str
    min_confidence: float = Field(ge=0.0, le=1.0)
    entry: str  # "news" | "confirmation"
    take_profit: float = Field(gt=0.0)
    stop_loss: float = Field(gt=0.0)
    max_hold_min: int = Field(gt=0)
    fee_roundtrip: float = Field(ge=0.0)
    backtest_net: float
    backtest_n: int = Field(ge=0)
    backtest_date: str


def _default_strategy_path() -> Path:
    env = os.environ.get("MARKET_AI_STRATEGY_PATH")
    if env:
        return Path(env)
    seen: set[Path] = set()
    for base in (Path.cwd(), Path(__file__).resolve().parent):
        for parent in (base, *base.parents):
            candidate = parent / "policy" / STRATEGY_FILENAME
            if candidate in seen:
                continue
            seen.add(candidate)
            if candidate.is_file():
                return candidate
    raise FileNotFoundError(
        f"Could not locate policy/{STRATEGY_FILENAME}. Set MARKET_AI_STRATEGY_PATH "
        "to its absolute path."
    )


def load_strategy(path: str | os.PathLike[str] | None = None) -> StrategyConfig:
    """Load and validate the exploit strategy from YAML."""
    resolved = Path(path) if path is not None else _default_strategy_path()
    data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Strategy file {resolved} did not parse to a mapping.")
    return StrategyConfig(**data)
