"""LLM interpretation: NewsEvent → InterpretedSignal (CONTRACT §2, FLAT).

Uses the Anthropic SDK with forced tool use so the model returns exactly the flat
schema. The tool's ``input_schema`` is generated from the Pydantic model, so there
is one source for the shape. The ``client`` is injectable for offline tests.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .config import DEFAULT_LIVE_MODEL
from .contracts import InterpretedSignal, NewsEvent

logger = logging.getLogger("intelligence.interpreter")

TOOL_NAME = "emit_interpreted_signal"

SYSTEM_PROMPT = (
    "You are a crypto market news interpreter. Read a single real-time headline "
    "(and optional body) and emit ONE structured trade-relevant interpretation by "
    "calling the `emit_interpreted_signal` tool. Rules:\n"
    "- Focus on events whose price impact plays out over minutes: macro regime "
    "shifts, exploits/hacks, depegs, regulation.\n"
    "- Always pick the single most affected instrument as a Binance USDT perp-style "
    "symbol (e.g. BTCUSDT, ETHUSDT). Prefer BTCUSDT/ETHUSDT when the event is "
    "market-wide or macro.\n"
    "- `direction` is the expected near-term price move: bullish, bearish, or "
    "neutral. Use neutral when the headline is not clearly tradable.\n"
    "- `confidence` (0..1) is your calibrated belief that the move happens in that "
    "direction within the horizon. Be honest; low is fine.\n"
    "- Classify `event_type` even for listings — downstream policy decides what is "
    "actionable, not you.\n"
    "- `rationale` must be a single concise sentence.\n"
    "Return only the tool call."
)


def build_tool() -> dict[str, Any]:
    """Anthropic tool definition derived from the InterpretedSignal schema."""
    return {
        "name": TOOL_NAME,
        "description": (
            "Emit the flat structured interpretation of a crypto news headline."
        ),
        "input_schema": InterpretedSignal.model_json_schema(),
    }


def _format_news(news: NewsEvent) -> str:
    parts = [f"HEADLINE: {news.title}"]
    if news.body:
        parts.append(f"BODY: {news.body}")
    if news.symbols:
        parts.append(f"SOURCE-TAGGED SYMBOLS: {', '.join(news.symbols)}")
    if news.published_at:
        parts.append(f"PUBLISHED_AT: {news.published_at.isoformat()}")
    return "\n".join(parts)


def _extract_tool_input(response: Any) -> dict[str, Any]:
    """Pull the tool_use input out of an Anthropic Messages response.

    Tolerant of both SDK objects and plain dicts (so tests can pass fakes).
    """
    content = getattr(response, "content", None)
    if content is None and isinstance(response, dict):
        content = response.get("content")
    for block in content or []:
        btype = getattr(block, "type", None)
        if btype is None and isinstance(block, dict):
            btype = block.get("type")
        if btype != "tool_use":
            continue
        data = getattr(block, "input", None)
        if data is None and isinstance(block, dict):
            data = block.get("input")
        if data is not None:
            return dict(data)
    raise ValueError("Anthropic response contained no tool_use block to interpret.")


def interpret(
    news: NewsEvent,
    *,
    model: str = DEFAULT_LIVE_MODEL,
    client: Any | None = None,
    system: str = SYSTEM_PROMPT,
    max_tokens: int = 512,
) -> InterpretedSignal:
    """Interpret one news event into a flat InterpretedSignal.

    ``client`` defaults to a real ``anthropic.Anthropic()`` (reads ANTHROPIC_API_KEY
    from the env). Pass a fake with a ``.messages.create`` method to run offline.
    Model-call latency is logged — it dominates time-to-signal.
    """
    if client is None:
        import anthropic  # local import: keep module importable without the SDK env

        client = anthropic.Anthropic()

    tool = build_tool()
    started = time.perf_counter()
    response = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": TOOL_NAME},
        messages=[{"role": "user", "content": _format_news(news)}],
    )
    latency_ms = (time.perf_counter() - started) * 1000.0

    signal = InterpretedSignal.model_validate(_extract_tool_input(response))
    logger.info(
        "interpret model=%s latency_ms=%.0f event_type=%s direction=%s confidence=%.2f",
        model,
        latency_ms,
        signal.event_type,
        signal.direction,
        signal.confidence,
    )
    return signal
