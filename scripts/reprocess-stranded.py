"""Settle signals stranded in NEW by an interpreter-auth outage.

Normal operation keeps NEW at ~0: the live pipeline interprets each headline the
moment it arrives. But the credential mount goes stale on token rotation (see
heal-interpreter-auth.sh), `claude -p` starts failing, and every headline that
arrives during that window is created as a NEW signal and then never advanced —
the live loop does not retroactively revisit them. They pile up until someone
reprocesses them. This is that someone, on a cron.

Per signal: interpret the headline now (same interpreter, subscription path); if
it doesn't qualify as a trade signal -> EXPIRED; if it does, replay confirmation
over the HISTORICAL kline window anchored at the news time (exactly
recover_pending's semantics — NOT today's prices) and settle to TRADE_SIGNAL or
EXPIRED. Each signal is committed the moment it is settled, so a mid-run death
(e.g. the heal cron recreating the backend) loses no progress: the next run picks
up whatever is still NEW.

Bounded by REPROCESS_LIMIT (default 120) so a single run cannot outlast the cron
interval; the remainder drains on the next tick. Oldest-first so a backlog clears
in the order it formed.

Runs INSIDE the backend container: docker exec -T backend python /tmp/<this>
"""
import asyncio
import os
from datetime import datetime, timedelta, timezone

from backend.db.repositories import SqlAlchemyRepository
from backend.live import build_orchestrator
from backend.settings import get_settings
from intelligence.confirmation import passes_trigger

LIMIT = int(os.environ.get("REPROCESS_LIMIT", "120"))


def now():
    return datetime.now(timezone.utc)


async def main():
    settings = get_settings()
    repo = SqlAlchemyRepository()
    orch = build_orchestrator(settings, repo, schedule_confirmation=False)
    stranded = await repo.list_signals(state="NEW", limit=1000)
    # oldest first: a backlog drains in the order it formed
    stranded.sort(key=lambda s: s.created_at)
    stranded = stranded[:LIMIT]
    print(f"{len(stranded)} stranded NEW signals (limit={LIMIT})", flush=True)
    ana = exp = trd = err = 0
    for i, sig in enumerate(stranded, 1):
        news = await repo.get_news_event(sig.news_event_id)
        if news is None:  # no payload to interpret; the window elapsed regardless
            await repo.update_signal(sig.model_copy(
                update={"state": "EXPIRED", "updated_at": now()}))
            exp += 1
            continue
        try:
            interp = await asyncio.to_thread(orch.interpret_fn, news)
        except Exception as e:
            print(f"[{i}] interpret FAILED {sig.id}: {str(e)[:120]}", flush=True)
            err += 1
            # If auth is broken, every remaining item will fail the same way and
            # each failure costs a ~90s timeout. Bail after the first few so the
            # run does not burn 3 hours against a dead interpreter — the heal cron
            # will restore auth and the next tick reprocesses cleanly.
            if err >= 3:
                print("3 consecutive interpret failures — auth likely broken; "
                      "leaving the rest for the next run", flush=True)
                break
            continue
        err = 0  # a success resets the consecutive-failure counter
        sig = sig.model_copy(update=dict(
            instrument=interp.instrument, direction=interp.direction,
            confidence=interp.confidence, event_type=interp.event_type,
            state="ANALYZED", updated_at=now()))
        try:
            analog = await orch.analog_fn(sig, news)
            if analog is not None:
                sig = sig.model_copy(update={"analog": analog})
        except Exception:
            pass  # enrichment is best-effort, same as the live path
        await repo.update_signal(sig)
        ana += 1
        if passes_trigger(interp.direction, interp.confidence, interp.event_type,
                          orch.policy):
            t0 = news.published_at or news.received_at
            deadline = t0 + timedelta(seconds=orch.policy.window_seconds)
            sig = sig.model_copy(update={"confirm_deadline": deadline,
                                         "updated_at": now()})
            outcome = None
            try:
                lb = orch.policy.pre_news_lookback_seconds
                series = await orch.price_feed.series_between(
                    sig.instrument, t0 - timedelta(seconds=lb), deadline)
                outcome = orch.confirm_fn(series, t0, sig.direction, orch.policy)
            except Exception as e:
                print(f"[{i}] price replay failed {sig.id}: {str(e)[:120]}",
                      flush=True)
            if outcome is not None and outcome.confirmed:
                await orch._confirm(sig, outcome)
                trd += 1
                print(f"[{i}] TRADE_SIGNAL {sig.instrument} {sig.direction} "
                      f"conf={sig.confidence:.2f} :: {sig.title[:70]}", flush=True)
            else:
                await orch._expire(sig, outcome)
                exp += 1
        else:
            await repo.update_signal(sig.model_copy(
                update={"state": "EXPIRED", "updated_at": now()}))
            exp += 1
        if i % 20 == 0:
            print(f"  ... {i}/{len(stranded)}", flush=True)
    print(f"DONE analyzed={ana} trade_signal={trd} expired={exp} "
          f"interpret_errors={err}", flush=True)


asyncio.run(main())
