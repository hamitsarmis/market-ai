"""FSM orchestrator: NewsEvent → Signal lifecycle (CONTRACT §5).

    NEW → ANALYZED → PENDING_CONFIRMATION → ( TRADE_SIGNAL | EXPIRED )

The interpreter/enrichment come from ``intelligence``; thresholds come from the
PolicyConfig (loaded from policy/). The live confirmation watcher reuses
``intelligence.confirmation.simulate_confirmation`` over a recent kline window, so it
runs the exact same criteria as the backtest. Every transition is persisted and
broadcast over the WS.

THIS is the live trading path, and it reads ``policy/confirmation-policy.yaml`` ONLY:
it trades every tradable_event_types entry (macro_regime, exploit, depeg, regulation),
it WAITS for price confirmation, and it has no take-profit / stop-loss / max-hold.
``policy/exploit-strategy.yaml`` (exploit-only, news-anchored, TP/SL) is an analysis +
dashboard layer and does NOT affect anything here. Changing the live behaviour means
changing this file and confirmation-policy.yaml.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional
from uuid import uuid4

from intelligence.config import PolicyConfig
from intelligence.confirmation import (
    ConfirmationOutcome,
    passes_trigger,
    simulate_confirmation,
)
from intelligence.interpreter_cli import InterpreterAuthError
from intelligence.contracts import (
    AnalogStats,
    ConfirmationResult,
    InterpretedSignal,
    NewsEvent,
    Signal,
)
from intelligence.prices import PriceSeries

from ..adapters.news import NewsSource
from ..adapters.price import PriceFeed
from ..db.repositories import Repository

logger = logging.getLogger("backend.fsm")

Broadcaster = Callable[[dict], Awaitable[None]]
InterpretFn = Callable[[NewsEvent], InterpretedSignal]
AnalogFn = Callable[[Signal, NewsEvent], Awaitable[Optional[AnalogStats]]]
ConfirmFn = Callable[[PriceSeries, datetime, str, PolicyConfig], ConfirmationOutcome]
# Returns None to interpret the item, or a short reason string to drop it (cheaply,
# before any LLM call). See intelligence.prefilter.NewsPreFilter.
PreFilterFn = Callable[[NewsEvent], Optional[str]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Orchestrator:
    def __init__(
        self,
        repo: Repository,
        price_feed: PriceFeed,
        policy: PolicyConfig,
        *,
        interpret_fn: InterpretFn,
        analog_fn: Optional[AnalogFn] = None,
        broadcaster: Optional[Broadcaster] = None,
        confirm_fn: ConfirmFn = simulate_confirmation,
        poll_interval: float = 5.0,
        schedule_confirmation: bool = True,
        default_instrument: str = "BTCUSDT",
        prefilter: Optional[PreFilterFn] = None,
        auth_failure_limit: int = 3,
        on_auth_exhausted: Optional[Callable[[], None]] = None,
    ) -> None:
        self.repo = repo
        self.price_feed = price_feed
        self.policy = policy
        self.interpret_fn = interpret_fn
        self.analog_fn = analog_fn
        self.broadcaster = broadcaster
        self.confirm_fn = confirm_fn
        self.poll_interval = poll_interval
        self.schedule_confirmation = schedule_confirmation
        self.default_instrument = default_instrument
        self.prefilter = prefilter
        # After this many CONSECUTIVE interpreter auth failures, give up and exit the
        # process so the container restart policy recreates it with a fresh credential
        # mount — instead of silently dropping every headline for days (the outage that
        # stranded ~2k signals at NEW). Injectable for tests.
        self.auth_failure_limit = auth_failure_limit
        self._on_auth_exhausted = on_auth_exhausted or (lambda: os._exit(1))
        self._auth_failures = 0
        self._drops = 0
        self._tasks: set[asyncio.Task] = set()

    # --- broadcast helper --------------------------------------------------
    async def _broadcast(self, message_type: str, signal: Signal) -> None:
        if self.broadcaster is None:
            return
        await self.broadcaster({"type": message_type, "signal": signal.model_dump(mode="json")})

    # --- main pipeline -----------------------------------------------------
    async def handle_news(self, news: NewsEvent) -> Signal:
        await self.repo.save_news_event(news)
        t0 = news.published_at or news.received_at

        signal = Signal(
            id=uuid4(),
            news_event_id=news.id,
            title=news.title,
            url=news.url,
            instrument=news.symbols[0] if news.symbols else self.default_instrument,
            direction="neutral",
            confidence=0.0,
            event_type="other",
            state="NEW",
            created_at=_now(),
            updated_at=_now(),
        )
        await self.repo.create_signal(signal)
        await self._broadcast("signal.created", signal)

        # interpret (sync SDK call — off the event loop) -> ANALYZED
        interp = await asyncio.to_thread(self.interpret_fn, news)
        signal = signal.model_copy(
            update=dict(
                instrument=interp.instrument,
                direction=interp.direction,
                confidence=interp.confidence,
                event_type=interp.event_type,
                state="ANALYZED",
                updated_at=_now(),
            )
        )
        if self.analog_fn is not None:
            try:
                analog = await self.analog_fn(signal, news)
                if analog is not None:
                    signal = signal.model_copy(update={"analog": analog})
            except Exception as exc:  # enrichment is best-effort
                logger.warning("enrichment failed for %s: %s", signal.id, exc)
        await self.repo.update_signal(signal)
        await self._broadcast("signal.updated", signal)

        # trigger -> PENDING_CONFIRMATION or EXPIRED
        if passes_trigger(interp.direction, interp.confidence, interp.event_type, self.policy):
            deadline = t0 + timedelta(seconds=self.policy.window_seconds)
            signal = signal.model_copy(
                update={"state": "PENDING_CONFIRMATION", "confirm_deadline": deadline, "updated_at": _now()}
            )
            await self.repo.update_signal(signal)
            await self._broadcast("signal.updated", signal)
            if self.schedule_confirmation:
                self._spawn(self._run_confirmation(signal, t0))
        else:
            signal = signal.model_copy(update={"state": "EXPIRED", "updated_at": _now()})
            await self.repo.update_signal(signal)
            await self._broadcast("signal.updated", signal)
        return signal

    # --- confirmation watcher ---------------------------------------------
    async def _run_confirmation(self, signal: Signal, t0: datetime) -> Signal:
        deadline = signal.confirm_deadline or (t0 + timedelta(seconds=self.policy.window_seconds))
        lookback = self.policy.pre_news_lookback_seconds + self.policy.window_seconds + 120
        last: Optional[ConfirmationOutcome] = None
        while True:
            try:
                series = await self.price_feed.recent_series(signal.instrument, lookback)
                last = self.confirm_fn(series, t0, signal.direction, self.policy)
            except Exception as exc:
                logger.warning("confirmation check failed for %s: %s", signal.id, exc)
            if last is not None and last.confirmed:
                return await self._confirm(signal, last)
            if _now() >= deadline:
                return await self._expire(signal, last)
            await asyncio.sleep(self.poll_interval)

    async def _confirm(self, signal: Signal, outcome: ConfirmationOutcome) -> Signal:
        result = ConfirmationResult(
            confirmed=True,
            confirmed_at=outcome.confirmed_at,
            trigger=outcome.trigger,
            price_at_signal=outcome.price_at_signal,
            price_at_confirm=outcome.price_at_confirm,
        )
        signal = signal.model_copy(
            update={"state": "TRADE_SIGNAL", "confirmation": result, "updated_at": _now()}
        )
        await self.repo.update_signal(signal)
        await self._broadcast("signal.updated", signal)
        logger.info("TRADE_SIGNAL %s %s %s", signal.instrument, signal.direction, signal.id)
        return signal

    async def _expire(self, signal: Signal, outcome: Optional[ConfirmationOutcome]) -> Signal:
        result = (
            ConfirmationResult(confirmed=False, price_at_signal=outcome.price_at_signal)
            if outcome is not None
            else None
        )
        signal = signal.model_copy(
            update={"state": "EXPIRED", "confirmation": result, "updated_at": _now()}
        )
        await self.repo.update_signal(signal)
        await self._broadcast("signal.updated", signal)
        return signal

    # --- crash recovery ----------------------------------------------------
    async def recover_pending(self) -> int:
        """Resolve signals stranded in PENDING_CONFIRMATION.

        The confirmation watcher is an in-memory asyncio task: a restart (or the
        auth self-exit) kills it and ``aclose()`` cancels it, leaving the DB row at
        PENDING_CONFIRMATION forever — the FSM never reaches a terminal state.
        Called on startup:

        - deadline already passed → replay ``simulate_confirmation`` over the
          HISTORICAL kline window around t0 (same criteria as live/backtest) and
          settle to TRADE_SIGNAL or EXPIRED.
        - deadline still in the future → re-spawn the live watcher.

        ``t0`` is recovered exactly as ``confirm_deadline - window_seconds``.
        """
        try:
            pending = await self.repo.list_signals(state="PENDING_CONFIRMATION", limit=1000)
        except Exception as exc:
            logger.warning("could not list pending signals for recovery: %s", exc)
            return 0
        if not pending:
            return 0

        window = timedelta(seconds=self.policy.window_seconds)
        now, settled = _now(), 0
        for signal in pending:
            deadline = signal.confirm_deadline
            if deadline is None:  # shouldn't happen; expire rather than strand it
                await self._expire(signal, None)
                settled += 1
                continue
            t0 = deadline - window
            if deadline > now:
                logger.info("re-arming confirmation watcher for %s", signal.id)
                self._spawn(self._run_confirmation(signal, t0))
                continue
            try:
                lookback = self.policy.pre_news_lookback_seconds
                series = await self.price_feed.series_between(
                    signal.instrument, t0 - timedelta(seconds=lookback), deadline
                )
                outcome = self.confirm_fn(series, t0, signal.direction, self.policy)
            except Exception as exc:
                logger.warning("recovery price fetch failed for %s: %s", signal.id, exc)
                outcome = None
            if outcome is not None and outcome.confirmed:
                await self._confirm(signal, outcome)
            else:
                await self._expire(signal, outcome)
            settled += 1
        if settled:
            logger.info("recovered %d stranded PENDING_CONFIRMATION signals", settled)
        return settled

    # --- live loop ---------------------------------------------------------
    async def run(self, news_source: NewsSource) -> None:
        logger.info("orchestrator live loop starting")
        async for news in news_source.stream():
            if self.prefilter is not None:
                reason = self.prefilter(news)
                if reason is not None:  # dropped cheaply, before any LLM call
                    self._drops += 1
                    logger.debug("prefilter dropped %s (%s): %s", news.id, reason, news.title)
                    if self._drops % 20 == 0:
                        logger.info("prefilter: %d non-candidate items dropped so far", self._drops)
                    continue
                logger.info("prefilter passed -> interpreting %s: %s", news.id, news.title)
            self._spawn(self._safe_handle(news))

    async def _safe_handle(self, news: NewsEvent) -> None:
        try:
            await self.handle_news(news)
        except InterpreterAuthError as exc:
            self._auth_failures += 1
            logger.error(
                "interpreter auth failure %d/%d on %s: %s",
                self._auth_failures,
                self.auth_failure_limit,
                news.id,
                exc,
            )
            if self._auth_failures >= self.auth_failure_limit:
                logger.critical(
                    "interpreter auth failing repeatedly — the mounted Claude Code token is "
                    "likely stale vs the host. Exiting so the container restart policy "
                    "recreates it with a fresh credential mount."
                )
                self._on_auth_exhausted()
            return
        except Exception:
            logger.exception("failed to handle news %s", news.id)
            return
        # a clean pass means the interpreter authenticated — reset the streak
        self._auth_failures = 0

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        for task in list(self._tasks):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
