"""Claude Code interpreter backend: NewsEvent → InterpretedSignal via `claude -p`.

Same contract as ``intelligence.interpreter.interpret``, but runs the model
through the Claude Code CLI in headless mode instead of the paid Anthropic API,
so interpretation is covered by the user's Claude Code subscription rather than
per-API-call billing. The flat schema (CONTRACT §2) is enforced with the CLI's
``--json-schema`` structured-output flag; we read the validated result from the
envelope's ``structured_output`` field.

Cost note (measured): each headless call carries ~13k tokens of Claude Code
system context — roughly 10x the direct API call. A pre-filter
(``intelligence.prefilter``) MUST gate this so the news firehose doesn't exhaust
the plan quota. See the project memory 'interpretation-via-claude-code-not-api'.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time

from .config import CLAUDE_CODE_BIN, DEFAULT_LIVE_MODEL
from .contracts import InterpretedSignal, NewsEvent
from .interpreter import SYSTEM_PROMPT, _format_news

logger = logging.getLogger("intelligence.interpreter_cli")

# Auth-failure markers. The Claude Code token is mounted read-only from the host;
# when the host rotates it (login / auto-refresh) the container's bind-mount can
# pin a stale inode and `claude -p` starts returning 401. That is distinct from a
# transient/model error — callers use it to trigger a restart (fresh mount) rather
# than silently dropping every item for days.
_AUTH_MARKERS = (
    "401",
    "invalid authentication",
    "failed to authenticate",
    "unauthorized",
    "authentication_error",
    # CLI refuses before calling the API (stale mounted token after a host-side
    # rotation); api_error_status stays null and the exit-1 stderr is empty, so
    # nothing else classifies it. This shape starved the interpreter for 34h on
    # 2026-07-10..12 without tripping the self-exit.
    "not logged in",
)


class InterpreterAuthError(RuntimeError):
    """`claude -p` failed to authenticate (stale/invalid mounted subscription token)."""


def _looks_like_auth_failure(*texts: str) -> bool:
    blob = " ".join(t for t in texts if t).lower()
    return any(marker in blob for marker in _AUTH_MARKERS)


def _build_cmd(
    news: NewsEvent, *, model: str, system: str, claude_bin: str
) -> list[str]:
    """Assemble the ``claude -p`` command. ``--json-schema`` takes INLINE JSON
    (not a file path); the flat InterpretedSignal schema drives structured output.
    """
    schema = json.dumps(InterpretedSignal.model_json_schema())
    return [
        claude_bin,
        "-p",
        _format_news(news),
        "--system-prompt",
        system,
        # Drop Claude Code's dynamic context (git status, dir listing, …); we only
        # want the interpreter persona. The base scaffold still costs ~13k tokens.
        "--exclude-dynamic-system-prompt-sections",
        "--json-schema",
        schema,
        "--model",
        model,
        "--output-format",
        "json",
    ]


def interpret_via_claude_code(
    news: NewsEvent,
    *,
    model: str = DEFAULT_LIVE_MODEL,
    system: str = SYSTEM_PROMPT,
    timeout_s: float = 90.0,
    claude_bin: str = CLAUDE_CODE_BIN,
) -> InterpretedSignal:
    """Interpret one news event into a flat InterpretedSignal via the Claude Code
    CLI. Raises on non-zero exit, timeout, or missing structured output — callers
    in a long run should catch and skip (one bad item shouldn't kill the loop).
    """
    cmd = _build_cmd(news, model=model, system=system, claude_bin=claude_bin)
    # Force subscription auth: if ANTHROPIC_API_KEY / auth token is set, Claude Code
    # uses API-KEY billing and ignores the claude.ai login — the exact per-call cost
    # we're avoiding. Strip them so `claude -p` uses the (mounted) Claude Code plan.
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
    }
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            stdin=subprocess.DEVNULL,  # `claude -p` also reads stdin; don't block on it
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"claude -p timed out after {timeout_s}s") from exc
    latency_ms = (time.perf_counter() - started) * 1000.0

    if proc.returncode != 0:
        detail = proc.stderr.strip()[:400]
        if _looks_like_auth_failure(proc.stderr, proc.stdout):
            raise InterpreterAuthError(
                f"claude -p auth failure (exit {proc.returncode}): {detail}"
            )
        raise RuntimeError(f"claude -p failed (exit {proc.returncode}): {detail}")

    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"claude -p returned non-JSON output: {proc.stdout.strip()[:400]}"
        ) from exc

    # A 401 can also come back as a well-formed envelope with exit 0.
    if envelope.get("is_error") and (
        envelope.get("api_error_status") == 401
        or _looks_like_auth_failure(str(envelope.get("result", "")))
    ):
        raise InterpreterAuthError(
            f"claude -p auth failure: {str(envelope.get('result'))[:200]}"
        )

    data = envelope.get("structured_output")
    if data is None:  # fall back to the result string if the field is absent
        result = envelope.get("result")
        if isinstance(result, str):
            try:
                data = json.loads(result)
            except json.JSONDecodeError:
                data = None
    if not isinstance(data, dict):
        raise ValueError("claude -p returned no structured_output to interpret.")

    signal = InterpretedSignal.model_validate(data)
    logger.info(
        "interpret(claude_code) model=%s latency_ms=%.0f cost_usd=%.4f "
        "event_type=%s direction=%s confidence=%.2f",
        model,
        latency_ms,
        float(envelope.get("total_cost_usd") or 0.0),
        signal.event_type,
        signal.direction,
        signal.confidence,
    )
    return signal
