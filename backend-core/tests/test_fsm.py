"""FSM transitions with an in-memory repo and injected fakes (no network/DB)."""

from datetime import datetime, timedelta, timezone

import numpy as np

from intelligence.config import PolicyConfig
from intelligence.confirmation import ConfirmationOutcome
from intelligence.contracts import InterpretedSignal, NewsEvent
from intelligence.prices import PriceSeries

from backend.db.repositories import InMemoryRepository
from backend.fsm.orchestrator import Orchestrator

POLICY = PolicyConfig(
    min_confidence=0.6,
    tradable_event_types=["macro_regime", "exploit", "depeg", "regulation"],
    window_seconds=180,
    pre_news_lookback_seconds=300,
    breakout_buffer_bps=5,
    momentum_lookback_seconds=60,
    volume_mult=1.5,
)


def _news() -> NewsEvent:
    now = datetime.now(timezone.utc)
    return NewsEvent(id="n1", source="x", received_at=now, published_at=now, title="t", symbols=["BTCUSDT"])


def _interp(**over) -> InterpretedSignal:
    base = dict(
        impact="high",
        event_type="macro_regime",
        instrument="BTCUSDT",
        direction="bullish",
        confidence=0.8,
        horizon="intraday",
        rationale="r",
    )
    base.update(over)
    return InterpretedSignal(**base)


def _tiny_series() -> PriceSeries:
    t = np.array(["2024-01-01T00:00:00"], dtype="datetime64[ns]")
    a = np.array([100.0])
    return PriceSeries("BTCUSDT", t, a, a, a, a, a, 60)


class _FakePriceFeed:
    async def recent_series(self, instrument, lookback_seconds, *, interval=None):
        return _tiny_series()


def _orch(interp, *, repo=None, broadcaster=None, confirm=None, schedule=False):
    return Orchestrator(
        repo or InMemoryRepository(),
        _FakePriceFeed(),
        POLICY,
        interpret_fn=lambda n: interp,
        broadcaster=broadcaster,
        confirm_fn=confirm or (lambda *a: ConfirmationOutcome(False)),
        schedule_confirmation=schedule,
        poll_interval=0.0,
    )


async def test_neutral_expires():
    repo, types = InMemoryRepository(), []

    async def bc(m):
        types.append(m["type"])

    sig = await _orch(_interp(direction="neutral"), repo=repo, broadcaster=bc).handle_news(_news())
    assert sig.state == "EXPIRED"
    assert types == ["signal.created", "signal.updated", "signal.updated"]
    assert (await repo.get_signal(sig.id)).state == "EXPIRED"


async def test_low_confidence_expires():
    sig = await _orch(_interp(confidence=0.3)).handle_news(_news())
    assert sig.state == "EXPIRED"


async def test_listing_not_tradable_expires():
    sig = await _orch(_interp(event_type="listing")).handle_news(_news())
    assert sig.state == "EXPIRED"


async def test_tradable_goes_pending_with_deadline():
    sig = await _orch(_interp()).handle_news(_news())
    assert sig.state == "PENDING_CONFIRMATION"
    assert sig.confirm_deadline is not None
    assert sig.instrument == "BTCUSDT" and sig.direction == "bullish"


async def test_confirmation_promotes_to_trade_signal():
    repo = InMemoryRepository()

    def confirm(series, t0, direction, policy):
        return ConfirmationOutcome(
            confirmed=True,
            confirmed_at=t0,
            trigger="breakout+momentum+volume",
            price_at_signal=100.0,
            price_at_confirm=101.0,
        )

    orch = _orch(_interp(), repo=repo, confirm=confirm)
    sig = await orch.handle_news(_news())
    final = await orch._run_confirmation(sig, t0=sig.created_at)
    assert final.state == "TRADE_SIGNAL"
    assert final.confirmation.confirmed is True
    assert final.confirmation.price_at_confirm == 101.0
    assert (await repo.get_signal(sig.id)).state == "TRADE_SIGNAL"


async def test_confirmation_deadline_expires():
    repo = InMemoryRepository()
    orch = _orch(
        _interp(), repo=repo, confirm=lambda *a: ConfirmationOutcome(False, price_at_signal=100.0)
    )
    sig = await orch.handle_news(_news())
    sig = sig.model_copy(update={"confirm_deadline": datetime.now(timezone.utc) - timedelta(seconds=1)})
    final = await orch._run_confirmation(sig, t0=sig.created_at)
    assert final.state == "EXPIRED"
    assert final.confirmation is not None and final.confirmation.confirmed is False


async def test_repeated_auth_failure_triggers_exit():
    """After `auth_failure_limit` CONSECUTIVE interpreter auth failures the
    orchestrator invokes its exit hook (prod: os._exit → container restart)."""
    from intelligence.interpreter_cli import InterpreterAuthError

    def boom(_news):
        raise InterpreterAuthError("claude -p auth failure (exit 1): 401")

    exits = []
    orch = Orchestrator(
        InMemoryRepository(),
        _FakePriceFeed(),
        POLICY,
        interpret_fn=boom,
        schedule_confirmation=False,
        auth_failure_limit=3,
        on_auth_exhausted=lambda: exits.append(True),
    )

    await orch._safe_handle(_news())
    await orch._safe_handle(_news())
    assert exits == []          # below the limit — no exit yet
    await orch._safe_handle(_news())
    assert exits == [True]      # third consecutive failure trips it


async def test_auth_failure_streak_resets_on_success():
    from intelligence.interpreter_cli import InterpreterAuthError

    calls = {"n": 0}

    def flaky(_news):
        calls["n"] += 1
        if calls["n"] == 1:
            raise InterpreterAuthError("401")
        return _interp(direction="neutral")  # clean pass (expires), no auth error

    exits = []
    orch = Orchestrator(
        InMemoryRepository(),
        _FakePriceFeed(),
        POLICY,
        interpret_fn=flaky,
        schedule_confirmation=False,
        auth_failure_limit=2,
        on_auth_exhausted=lambda: exits.append(True),
    )

    await orch._safe_handle(_news())   # 1st: auth failure -> streak 1
    await orch._safe_handle(_news())   # success -> streak resets to 0
    await orch._safe_handle(_news())   # would be streak 1 again if reset worked... but it's a success too
    assert exits == []                 # never hit the limit because the streak reset
    assert orch._auth_failures == 0


async def test_recover_pending_expired_deadline_settles_via_history():
    """A PENDING_CONFIRMATION whose deadline passed (watcher died in a restart) is
    replayed over historical klines and settled — not stranded forever."""
    from datetime import timedelta

    repo = InMemoryRepository()
    orch = _orch(_interp(), repo=repo, schedule=False)
    sig = await orch.handle_news(_news())
    assert sig.state == "PENDING_CONFIRMATION"

    # deadline in the past → recovery must resolve it
    stale = sig.model_copy(
        update={"confirm_deadline": datetime.now(timezone.utc) - timedelta(seconds=1)}
    )
    await repo.update_signal(stale)

    class _HistoryFeed(_FakePriceFeed):
        async def series_between(self, instrument, start, end, *, interval=None):
            return _tiny_series()

    orch.price_feed = _HistoryFeed()
    orch.confirm_fn = lambda *a: ConfirmationOutcome(
        confirmed=True, confirmed_at=stale.created_at, trigger="t",
        price_at_signal=100.0, price_at_confirm=101.0,
    )
    assert await orch.recover_pending() == 1
    assert (await repo.get_signal(sig.id)).state == "TRADE_SIGNAL"


async def test_recover_pending_expires_when_price_unavailable():
    from datetime import timedelta

    repo = InMemoryRepository()
    orch = _orch(_interp(), repo=repo, schedule=False)
    sig = await orch.handle_news(_news())
    await repo.update_signal(
        sig.model_copy(update={"confirm_deadline": datetime.now(timezone.utc) - timedelta(seconds=1)})
    )
    # default _FakePriceFeed has no series_between → NotImplementedError → EXPIRED
    assert await orch.recover_pending() == 1
    assert (await repo.get_signal(sig.id)).state == "EXPIRED"


async def test_recover_pending_rearms_watcher_when_deadline_in_future():
    """Deadline not yet reached → re-spawn the live watcher, don't settle early."""
    repo = InMemoryRepository()
    orch = _orch(_interp(), repo=repo, schedule=False)
    sig = await orch.handle_news(_news())
    assert sig.confirm_deadline > datetime.now(timezone.utc)

    settled = await orch.recover_pending()
    assert settled == 0  # nothing settled...
    assert len(orch._tasks) == 1  # ...a watcher was re-armed instead
    await orch.aclose()


async def test_live_fsm_does_not_use_the_exploit_strategy():
    """Guard the analysis/live split: the live FSM trades every tradable category and
    waits for confirmation. It must NOT silently start following exploit-strategy.yaml
    (exploit-only, news-anchored, TP/SL) — that's a display layer."""
    from intelligence.config import load_strategy

    strategy = load_strategy()
    assert strategy.event_type == "exploit" and strategy.entry == "news"

    # a macro_regime signal is OUT of the strategy but MUST still trade live...
    sig = await _orch(_interp(event_type="macro_regime")).handle_news(_news())
    assert sig.state == "PENDING_CONFIRMATION"  # traded, and waiting for confirmation
    assert sig.confirm_deadline is not None     # i.e. NOT news-anchored/instant

    # ...and an exploit signal goes through the same confirmation wait, no TP/SL.
    sig = await _orch(_interp(event_type="exploit")).handle_news(_news())
    assert sig.state == "PENDING_CONFIRMATION"
