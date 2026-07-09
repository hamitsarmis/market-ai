"""Execute the exploit strategy's exits (dry-run) against the real minute-price path.

The live FSM keeps doing what it always did: all four tradable categories, waiting for
price confirmation, no TP/SL. That path keeps accruing out-of-sample data and its FSM
shape stays exactly as CONTRACT §5 defines it.

This is an ADDITIVE layer beside it. For every signal the strategy would have taken
(policy/exploit-strategy.yaml: event_type + min_confidence + direction≠neutral), it
enters at the NEWS instant — `confirmation.price_at_signal`, not the confirmation
price, because waiting for confirmation is what destroys the edge (~+0.18%/trade of
the move is gone by then) — and then walks the post-entry 1m klines applying the
strategy's take-profit / stop-loss / max-hold. The realized exit is stored under
``signals.outcome["strategy"]`` so the dashboard can show a P&L that is actually
achievable, rather than a news-anchored number nobody could have captured.

Nothing is executed. No orders. It records what the strategy WOULD have realized.

    docker compose exec backend python -m backend.fsm.strategy_exit --once
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from intelligence.config import StrategyConfig, load_strategy
from intelligence.contracts import Signal
from intelligence.tp_sl import Bar, simulate_tp_sl

from ..adapters.price import PriceFeed
from ..db.repositories import Repository

logger = logging.getLogger("backend.strategy_exit")

OUTCOME_KEY = "strategy"


def matches(signal: Signal, s: StrategyConfig) -> bool:
    """Would the strategy have taken this signal? (state is irrelevant — the strategy
    does not wait for confirmation, so EXPIRED signals count too.)"""
    return (
        signal.event_type == s.event_type
        and signal.confidence >= s.min_confidence
        and signal.direction != "neutral"
    )


def news_entry(signal: Signal) -> Optional[float]:
    """The stored price AT the news instant (t0).

    NOT a fillable price — by the time the news exists, the market has moved. Kept only
    as the gate for "did we have a price for this signal at all". The actual entry is
    the open of the first bar AFTER t0 (see `_exit_one`), which is what
    `backend.backtest_tpsl --anchor news` uses, so the dashboard and the validated
    backtest measure the same rule. Using t0's price instead shifted entries by up to
    0.46% on illiquid names — enough to flip trades between TP and SL.
    """
    conf = signal.confirmation
    p = conf.price_at_signal if conf else None
    return p if isinstance(p, (int, float)) and p > 0 else None


class StrategyExitFiller:
    def __init__(
        self,
        repo: Repository,
        price_feed: PriceFeed,
        strategy: Optional[StrategyConfig] = None,
        *,
        interval: float = 300.0,
        batch: int = 50,
        broadcaster=None,
    ) -> None:
        self.repo = repo
        self.price_feed = price_feed
        self.strategy = strategy or load_strategy()
        self.interval = interval
        self.batch = batch
        self.broadcaster = broadcaster

    async def _broadcast(self, signal: Signal) -> None:
        if self.broadcaster is None:
            return
        try:
            await self.broadcaster(
                {"type": "signal.updated", "signal": signal.model_dump(mode="json")}
            )
        except Exception as exc:
            logger.debug("strategy-exit broadcast failed for %s: %s", signal.id, exc)

    async def _candidates(self, now: datetime) -> list[Signal]:
        """Strategy signals whose max-hold window has fully elapsed and that have no
        exit recorded yet. Older-first so a partial run makes chronological progress."""
        cutoff = now - timedelta(minutes=self.strategy.max_hold_min + 2)
        signals = await self.repo.list_signals(
            event_type=self.strategy.event_type, limit=10_000
        )
        out = [
            s
            for s in signals
            if matches(s, self.strategy)
            and s.created_at <= cutoff
            and news_entry(s) is not None
            and OUTCOME_KEY not in (s.outcome or {})
        ]
        out.sort(key=lambda s: s.created_at)
        return out[: self.batch]

    async def _exit_one(self, signal: Signal, now: datetime) -> Optional[str]:
        t0 = signal.created_at
        hold = self.strategy.max_hold_min
        series = await self.price_feed.series_between(
            signal.instrument, t0, t0 + timedelta(minutes=hold + 2)
        )
        # Bars strictly AFTER t0 (iter_between is left-open). The bar *containing* the
        # news instant began up to 59s earlier, so its high/low describe PRE-news price
        # action we could not have traded; letting it fire a TP/SL would be a stop that
        # "triggers" before entry existed.
        rows = list(series.iter_between(t0, t0 + timedelta(minutes=hold)))
        if len(rows) < 2:
            return None  # not enough price path yet; retry next cycle

        # Entry = the open of that first post-news bar. This is the same definition
        # `backend.backtest_tpsl --anchor news` uses, so the number shown on the
        # dashboard and the strategy's validated backtest measure the same rule.
        entry = float(rows[0][1])
        if entry <= 0:
            return None
        bars = [Bar(high=h, low=lo, close=c) for _t, _o, h, lo, c, _v in rows]

        r = simulate_tp_sl(
            bars, entry, signal.direction,
            tp=self.strategy.take_profit, sl=self.strategy.stop_loss, max_hold_bars=hold,
        )
        net = r.ret - self.strategy.fee_roundtrip
        record = {
            "name": self.strategy.name,
            "entry": entry,
            "entry_at": t0.isoformat(),
            "ret": r.ret,            # gross, direction-adjusted
            "net": net,              # after the strategy's round-trip fee
            "reason": r.reason,      # tp | sl | time
            "bars_held": r.bars_held,
            "tp": self.strategy.take_profit,
            "sl": self.strategy.stop_loss,
            "fee": self.strategy.fee_roundtrip,
        }
        merged = {**(signal.outcome or {}), OUTCOME_KEY: record}
        updated = signal.model_copy(update={"outcome": merged, "updated_at": now})
        await self.repo.update_signal(updated)
        await self._broadcast(updated)
        return r.reason

    async def run_once(self) -> int:
        now = datetime.now(timezone.utc)
        done = 0
        reasons: dict[str, int] = {}
        for signal in await self._candidates(now):
            try:
                reason = await self._exit_one(signal, now)
            except Exception as exc:
                logger.warning("strategy exit failed for %s: %s", signal.id, exc)
                continue
            if reason:
                reasons[reason] = reasons.get(reason, 0) + 1
                done += 1
        if done:
            logger.info("strategy exits recorded: %d %s", done, reasons)
        return done

    async def run(self) -> None:
        logger.info(
            "strategy-exit loop starting (%s: %s conf>=%.2f TP %.3f SL %.3f hold %dm)",
            self.strategy.name, self.strategy.event_type, self.strategy.min_confidence,
            self.strategy.take_profit, self.strategy.stop_loss, self.strategy.max_hold_min,
        )
        while True:
            try:
                await self.run_once()
            except Exception:
                logger.exception("strategy-exit loop error")
            await asyncio.sleep(self.interval)


def _main() -> int:
    import argparse

    from ..adapters.price import make_price_feed
    from ..db.base import dispose_engine
    from ..db.repositories import SqlAlchemyRepository
    from ..settings import get_settings

    p = argparse.ArgumentParser(prog="python -m backend.fsm.strategy_exit")
    p.add_argument("--once", action="store_true", help="one pass, then exit")
    p.add_argument("--batch", type=int, default=200)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    async def go() -> int:
        settings = get_settings()
        filler = StrategyExitFiller(
            SqlAlchemyRepository(), make_price_feed(settings), batch=args.batch
        )
        try:
            total = 0
            while True:
                n = await filler.run_once()
                total += n
                if args.once or n == 0:
                    break
            print(f"recorded {total} strategy exits")
            return 0
        finally:
            await dispose_engine()

    return asyncio.run(go())


if __name__ == "__main__":
    raise SystemExit(_main())
