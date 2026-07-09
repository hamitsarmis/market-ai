"""Dry-run strategy exits: news-anchored entry + TP/SL over the real minute path."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import numpy as np
import pytest

from intelligence.config import StrategyConfig
from intelligence.contracts import ConfirmationResult, Signal
from intelligence.prices import PriceSeries

from backend.db.repositories import InMemoryRepository
from backend.fsm.strategy_exit import OUTCOME_KEY, StrategyExitFiller, matches, news_entry

STRAT = StrategyConfig(
    name="exploit_v1", event_type="exploit", min_confidence=0.6, entry="news",
    take_profit=0.012, stop_loss=0.005, max_hold_min=60, fee_roundtrip=0.001,
    backtest_net=0.08, backtest_n=43, backtest_date="2026-07-08",
)


def _sig(*, event_type="exploit", conf=0.8, direction="bullish", px_signal=100.0,
         age_min=90, outcome=None) -> Signal:
    t0 = datetime.now(timezone.utc) - timedelta(minutes=age_min)
    return Signal(
        id=uuid4(), news_event_id="n", instrument="BTCUSDT", direction=direction,
        confidence=conf, event_type=event_type, state="EXPIRED",
        created_at=t0, updated_at=t0, outcome=outcome,
        confirmation=ConfirmationResult(confirmed=False, price_at_signal=px_signal),
    )


def _series(t0, closes, *, highs=None, lows=None) -> PriceSeries:
    """Bars start one minute BEFORE t0: the strategy only uses bars strictly after the
    news instant (the t0 bar carries pre-news high/low), so index 0 is never consumed."""
    n = len(closes)
    times = np.array([np.datetime64(int((t0 + timedelta(minutes=i - 1)).timestamp()), "s")
                      for i in range(n)], dtype="datetime64[ns]")
    c = np.array(closes, float)
    h = np.array(highs if highs else closes, float)
    lo = np.array(lows if lows else closes, float)
    return PriceSeries("BTCUSDT", times, c, h, lo, c, np.ones(n), 60)


class _Feed:
    def __init__(self, series):
        self.series = series

    async def series_between(self, instrument, start, end, *, interval=None):
        return self.series

    async def recent_series(self, instrument, lookback_seconds, *, interval=None):
        return self.series


def test_matches_only_the_strategy_slice():
    assert matches(_sig(), STRAT)
    assert not matches(_sig(event_type="macro_regime"), STRAT)   # wrong category
    assert not matches(_sig(conf=0.5), STRAT)                    # below min_confidence
    assert not matches(_sig(direction="neutral"), STRAT)         # no bias
    # state is irrelevant: the strategy never waits for confirmation
    assert matches(_sig().model_copy(update={"state": "EXPIRED"}), STRAT)


def test_news_entry_gate_reads_the_t0_price_not_the_confirmation_price():
    """news_entry only gates "do we have a price for this signal"; the entry actually
    used is the first post-news bar's open (see test below)."""
    s = _sig(px_signal=123.0)
    s = s.model_copy(update={"confirmation": ConfirmationResult(
        confirmed=True, price_at_signal=123.0, price_at_confirm=130.0)})
    assert news_entry(s) == 123.0  # NOT 130.0 — confirmation entry is what kills the edge


async def test_entry_is_the_first_post_news_bar_open():
    """price_at_signal (the pre-news price) is not fillable. The entry must be the open
    of the first bar after t0 — the same definition the validated backtest uses."""
    repo = InMemoryRepository()
    s = _sig(px_signal=100.0)
    await repo.create_signal(s)
    # bars: [t0-1m, t0, t0+1m ...]; the t0+1m bar opens at 102.0
    series = _series(s.created_at, [100.0, 100.0, 102.0, 102.0],
                     highs=[100.1, 100.1, 102.1, 102.1], lows=[99.9, 99.9, 101.9, 101.9])
    await StrategyExitFiller(repo, _Feed(series), STRAT).run_once()
    assert (await repo.get_signal(s.id)).outcome[OUTCOME_KEY]["entry"] == 102.0


async def test_take_profit_exit_is_recorded_net_of_fees():
    repo = InMemoryRepository()
    s = _sig()
    await repo.create_signal(s)
    # bars: [t0-1m (pre-news, ignored), t0 (ignored), t0+1m, t0+2m]
    # entry = open of the t0+1m bar = 100.0; its high 101.5 = +1.5% >= tp 1.2%
    series = _series(s.created_at, [100.0, 100.0, 100.0, 101.4],
                     highs=[105.0, 100.1, 101.5, 101.5], lows=[95.0, 99.9, 99.9, 100.2])
    await StrategyExitFiller(repo, _Feed(series), STRAT).run_once()

    rec = (await repo.get_signal(s.id)).outcome[OUTCOME_KEY]
    assert rec["reason"] == "tp"
    assert rec["ret"] == pytest.approx(0.012)
    assert rec["net"] == pytest.approx(0.012 - 0.001)  # fee charged
    assert rec["entry"] == 100.0  # open of the first post-news bar, not price_at_signal


async def test_stop_loss_exit():
    repo = InMemoryRepository()
    s = _sig()
    await repo.create_signal(s)
    series = _series(s.created_at, [100.0, 100.0, 100.0, 99.3],
                     highs=[100.1, 100.1, 100.1, 99.5], lows=[99.9, 99.9, 99.4, 99.4])
    await StrategyExitFiller(repo, _Feed(series), STRAT).run_once()
    rec = (await repo.get_signal(s.id)).outcome[OUTCOME_KEY]
    assert rec["reason"] == "sl" and rec["ret"] == pytest.approx(-0.005)


async def test_existing_outcome_keys_are_preserved():
    """The horizon backfill and the strategy record share `outcome` — neither may
    clobber the other."""
    repo = InMemoryRepository()
    s = _sig(outcome={"5m": 0.003, "15m": 0.004})
    await repo.create_signal(s)
    series = _series(s.created_at, [100.0, 100.0, 100.0, 101.4],
                     highs=[100.1, 100.1, 101.5, 101.5], lows=[99.9, 99.9, 99.9, 100.2])
    await StrategyExitFiller(repo, _Feed(series), STRAT).run_once()
    out = (await repo.get_signal(s.id)).outcome
    assert out["5m"] == 0.003 and out["15m"] == 0.004  # preserved
    assert OUTCOME_KEY in out


async def test_too_young_is_skipped_until_max_hold_elapses():
    repo = InMemoryRepository()
    fresh = _sig(age_min=5)  # max_hold 60m has not elapsed
    await repo.create_signal(fresh)
    series = _series(fresh.created_at, [100.0, 100.0, 101.4, 101.4],
                     highs=[100.1, 100.1, 101.5, 101.5], lows=[99.9, 99.9, 100.2, 100.2])
    assert await StrategyExitFiller(repo, _Feed(series), STRAT).run_once() == 0


async def test_a_recorded_exit_is_not_redone():
    repo = InMemoryRepository()
    old = _sig(age_min=90)
    await repo.create_signal(old)
    series = _series(old.created_at, [100.0, 100.0, 101.4, 101.4],
                     highs=[100.1, 100.1, 101.5, 101.5], lows=[99.9, 99.9, 100.2, 100.2])
    filler = StrategyExitFiller(repo, _Feed(series), STRAT)
    assert await filler.run_once() == 1
    assert await filler.run_once() == 0  # already has a record -> not redone


async def test_pre_news_bars_cannot_trigger_the_stop_or_target():
    """Bars at/before t0 began before the news, so their high/low describe price action
    we could not have traded. If they were consumed, the +5%/-5% range here would fire a
    TP (or SL) immediately. Every post-news bar is flat, so the only correct exit is
    'time' — the assertion discriminates between the two behaviours."""
    repo = InMemoryRepository()
    s = _sig()
    await repo.create_signal(s)
    series = _series(
        s.created_at,
        closes=[100.0, 100.0, 100.02, 100.02],
        highs=[105.0, 105.0, 100.05, 100.05],   # ±5% BEFORE and AT the news instant
        lows=[95.0, 95.0, 99.98, 99.98],        # post-news bars stay inside TP/SL
    )
    await StrategyExitFiller(repo, _Feed(series), STRAT).run_once()
    rec = (await repo.get_signal(s.id)).outcome[OUTCOME_KEY]
    assert rec["reason"] == "time"  # not "tp"/"sl" — pre-news range ignored
