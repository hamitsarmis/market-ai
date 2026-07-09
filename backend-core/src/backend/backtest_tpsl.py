"""TP/SL grid backtest over the live-confirmed trades, using REAL minute klines.

Reads TRADE_SIGNAL signals (entry = confirmation price/time) from Postgres, fetches
each trade's post-entry 1m klines from Binance, and sweeps a TP x SL grid with
``intelligence.tp_sl`` against the real intra-trade price path — reporting the
fee-adjusted net for the whole set and the exploit subset, versus the current
fixed-5m exit. Answers: does locking gains with a take-profit beat holding to 5m?

    docker compose exec backend python -m backend.backtest_tpsl
    docker compose exec backend python -m backend.backtest_tpsl --max-hold-min 60

Read-only: fetches prices and computes; writes nothing.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import timezone

from intelligence.datafeeds.binance import fetch_klines
from intelligence.tp_sl import Bar, simulate_tp_sl, simulate_trailing

from .db.base import dispose_engine
from .db.repositories import SqlAlchemyRepository
from .settings import get_settings

FEE_ROUNDTRIP = 0.001  # 0.10% round-trip — USDT-M futures taker (0.05% each way)
TP_GRID = [0.005, 0.008, 0.010, 0.012]
SL_GRID = [0.003, 0.005, 0.008]
TP_ONLY_HOLDS = [5, 15, 60]  # minutes — time-exit caps for the no-SL variant
TRAIL_GRID = [0.003, 0.005, 0.008, 0.012]
ARM_GRID = [0.0, 0.005]  # trail from entry, or only after +0.5% profit
_NO_SL = 10.0  # 1000% → never triggers, so the trade exits on TP or time only


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _dir_adjust(direction: str, raw: float) -> float:
    return -raw if direction == "bearish" else raw


async def _load_trades_with_bars(
    settings,
    max_hold_min: int,
    *,
    anchor: str = "confirmation",
    event_type: str | None = None,
    min_confidence: float = 0.0,
) -> list[dict]:
    """Each trade + its post-entry 1m bars (fetched once, reused across the grid).

    anchor='confirmation': enter at price_at_confirm/confirmed_at (only TRADE_SIGNAL).
    anchor='news': enter at the first post-news bar's open, from created_at (ANY
    interpreted signal — i.e. skip confirmation). event_type/min_confidence screen it.
    The 5m baseline is recomputed from the SAME minute klines so it's consistent with
    the exit sims (not the news-anchored stored outcome).
    """
    repo = SqlAlchemyRepository()
    trades: list[dict] = []
    try:
        state = "TRADE_SIGNAL" if anchor == "confirmation" else None
        signals = await repo.list_signals(state=state, limit=10_000_000)
        for s in signals:
            if s.direction == "neutral":
                continue
            if event_type is not None and s.event_type != event_type:
                continue
            if s.confidence < min_confidence:
                continue

            if anchor == "confirmation":
                conf = s.confirmation
                if conf is None or conf.price_at_confirm is None or conf.confirmed_at is None:
                    continue
                t0, entry = conf.confirmed_at, conf.price_at_confirm
            else:  # news
                t0, entry = s.created_at, None  # entry filled from first post-news bar

            start_ms = int(_aware(t0).timestamp() * 1000)
            end_ms = start_ms + (max_hold_min + 2) * 60 * 1000
            try:
                rows = await asyncio.to_thread(
                    fetch_klines, s.instrument, "1m", start_ms, end_ms,
                    base_url=settings.binance_base_url, pause=0.0,
                )
            except Exception:
                continue  # delisted / unknown symbol on Binance → skip this trade
            post = [r for r in rows if r["open_time"] >= start_ms]
            if len(post) < 6:  # need at least ~5m of bars
                continue
            if entry is None:
                entry = post[0]["open"]
            if entry <= 0:
                continue
            bars = [Bar(r["high"], r["low"], r["close"]) for r in post]
            close5 = post[min(4, len(post) - 1)]["close"]
            base5 = _dir_adjust(s.direction, (close5 - entry) / entry)
            trades.append(
                {
                    "entry": entry,
                    "direction": s.direction,
                    "event_type": s.event_type,
                    "bars": bars,
                    "base5": base5,
                }
            )
    finally:
        await dispose_engine()
    return trades


def _stats(rets: list[float]) -> dict:
    """Fee-adjusted per-trade stats. Win rate / profit factor are computed NET (each
    trade pays the round-trip fee), because a gross-positive trade that can't cover
    the fee is a loser in reality."""
    n = len(rets)
    gross = sum(rets)
    if n == 0:
        return {"n": 0, "gross": 0.0, "net": 0.0, "win_rate": 0.0, "pf": None,
                "avg_win": 0.0, "avg_loss": 0.0}
    net_rets = [r - FEE_ROUNDTRIP for r in rets]
    wins = [r for r in net_rets if r > 0]
    losses = [r for r in net_rets if r < 0]
    gp, gl = sum(wins), -sum(losses)
    return {
        "n": n,
        "gross": gross,
        "net": gross - n * FEE_ROUNDTRIP,
        "win_rate": len(wins) / n,
        "pf": (gp / gl) if gl > 0 else None,  # None = no losers (undefined)
        "avg_win": (gp / len(wins)) if wins else 0.0,
        "avg_loss": (-gl / len(losses)) if losses else 0.0,
    }


def _fmt_stats(s: dict) -> str:
    pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
    return (
        f"win {100*s['win_rate']:.0f}%  PF {pf}  "
        f"avgW {100*s['avg_win']:+.2f}%  avgL {100*s['avg_loss']:+.2f}%"
    )


def _sweep(trades: list[dict], tp: float, sl: float, max_hold_bars: int, same_bar: str = "sl") -> dict:
    rets: list[float] = []
    reasons = {"tp": 0, "sl": 0, "time": 0}
    for t in trades:
        r = simulate_tp_sl(
            t["bars"], t["entry"], t["direction"], tp=tp, sl=sl,
            max_hold_bars=max_hold_bars, same_bar=same_bar,
        )
        rets.append(r.ret)
        reasons[r.reason] += 1
    return {**_stats(rets), "reasons": reasons}


def _baseline(trades: list[dict]) -> dict:
    return _stats([t["base5"] for t in trades if t["base5"] is not None])


def _report(label: str, trades: list[dict], max_hold_bars: int) -> None:
    base = _baseline(trades)
    print(f"\n=== {label}  (n={len(trades)}) ===")
    print(
        f"  baseline fixed-5m exit:   gross {100*base['gross']:+.2f}%   "
        f"net {100*base['net']:+.2f}%   {_fmt_stats(base)}"
    )
    print("  TP/SL grid — net, fee-adjusted (conservative SL-first tie-break):")
    print("        " + "  ".join(f"SL {int(sl*1000)/10:g}%".rjust(9) for sl in SL_GRID))
    best = None
    for tp in TP_GRID:
        cells = []
        for sl in SL_GRID:
            r = _sweep(trades, tp, sl, max_hold_bars, same_bar="sl")
            cells.append(f"{100*r['net']:+.2f}%".rjust(9))
            if best is None or r["net"] > best["net"]:
                best = {"tp": tp, "sl": sl, **r}
        print(f"  TP {tp*100:>4.1f}% " + "  ".join(cells))
    if best is not None:
        rr = best["reasons"]
        # bracket the true result with the optimistic (TP-first) tie-break at the same knobs
        opt = _sweep(trades, best["tp"], best["sl"], max_hold_bars, same_bar="tp")
        print(
            f"  best conservative: TP {best['tp']*100:.1f}% / SL {best['sl']*100:.1f}%  "
            f"net {100*best['net']:+.2f}%  {_fmt_stats(best)}  "
            f"(tp={rr['tp']} sl={rr['sl']} time={rr['time']})"
        )
        print(
            f"  same knobs, optimistic tie-break: net {100*opt['net']:+.2f}%  "
            f"→ true result is bracketed in [{100*best['net']:+.2f}%, {100*opt['net']:+.2f}%]"
        )


def _report_tp_only(label: str, trades: list[dict]) -> None:
    """No stop-loss: exit early only if TP is hit, else at the time-exit cap. This
    locks winners early without cutting losers in the intra-trade noise."""
    base = _baseline(trades)
    print(f"\n=== {label} — TP-only, NO stop-loss  (n={len(trades)}) ===")
    print(f"  baseline fixed-5m exit: net {100*base['net']:+.2f}%   {_fmt_stats(base)}")
    print("  net, fee-adjusted:")
    print("           " + "  ".join(f"TP {tp*100:.1f}%".rjust(9) for tp in TP_GRID))
    best = None
    for hold in TP_ONLY_HOLDS:
        cells = []
        for tp in TP_GRID:
            r = _sweep(trades, tp, _NO_SL, hold)
            cells.append(f"{100*r['net']:+.2f}%".rjust(9))
            if best is None or r["net"] > best["net"]:
                best = {"tp": tp, "hold": hold, **r}
        print(f"  hold {hold:>3d}m " + "  ".join(cells))
    if best is not None:
        rr = best["reasons"]
        print(
            f"  best: TP {best['tp']*100:.1f}% / hold {best['hold']}m  "
            f"net {100*best['net']:+.2f}%  {_fmt_stats(best)}  "
            f"(tp={rr['tp']} time={rr['time']})"
        )


def _sweep_trailing(trades: list[dict], trail: float, arm: float, max_hold_bars: int) -> dict:
    rets: list[float] = []
    reasons = {"trail": 0, "time": 0}
    for t in trades:
        r = simulate_trailing(
            t["bars"], t["entry"], t["direction"], trail=trail, max_hold_bars=max_hold_bars, arm=arm
        )
        rets.append(r.ret)
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
    return {**_stats(rets), "reasons": reasons}


def _report_trailing(label: str, trades: list[dict], max_hold_bars: int) -> None:
    base = _baseline(trades)
    print(f"\n=== {label} — TRAILING stop  (n={len(trades)}) ===")
    print(f"  baseline fixed-5m exit: net {100*base['net']:+.2f}%   {_fmt_stats(base)}")
    print("  net, fee-adjusted:")
    print("           " + "  ".join(f"trail {t*100:.1f}%".rjust(9) for t in TRAIL_GRID))
    best = None
    for arm in ARM_GRID:
        cells = []
        for trail in TRAIL_GRID:
            r = _sweep_trailing(trades, trail, arm, max_hold_bars)
            cells.append(f"{100*r['net']:+.2f}%".rjust(9))
            if best is None or r["net"] > best["net"]:
                best = {"trail": trail, "arm": arm, **r}
        print(f"  arm {arm*100:.1f}% " + "  ".join(cells))
    if best is not None:
        rr = best["reasons"]
        print(
            f"  best: trail {best['trail']*100:.1f}% / arm {best['arm']*100:.1f}%  "
            f"net {100*best['net']:+.2f}%  {_fmt_stats(best)}  "
            f"(trail={rr.get('trail',0)} time={rr.get('time',0)})"
        )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m backend.backtest_tpsl")
    p.add_argument("--max-hold-min", type=int, default=240, help="time-exit cap in minutes (default 4h)")
    p.add_argument("--anchor", choices=["confirmation", "news"], default="confirmation")
    p.add_argument("--event-type", help="filter (e.g. exploit)")
    p.add_argument("--min-confidence", type=float, default=0.0)
    args = p.parse_args(argv)

    settings = get_settings()
    scope = f"anchor={args.anchor}"
    if args.event_type:
        scope += f", {args.event_type}"
    if args.min_confidence:
        scope += f", conf≥{args.min_confidence}"
    print(f"fetching minute klines ({scope}, max-hold {args.max_hold_min}m)…")
    trades = asyncio.run(
        _load_trades_with_bars(
            settings, args.max_hold_min,
            anchor=args.anchor, event_type=args.event_type, min_confidence=args.min_confidence,
        )
    )
    if not trades:
        print("no trades with price data found for that scope.")
        return 1

    label = args.event_type or "ALL"
    _report(label, trades, args.max_hold_min)
    _report_tp_only(label, trades)
    _report_trailing(label, trades, args.max_hold_min)

    print(
        f"\n(fee {FEE_ROUNDTRIP*100:.2f}% round-trip futures; TP/SL fills at level, "
        f"SL-first on same-bar ties; trailing optimistic intrabar)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
