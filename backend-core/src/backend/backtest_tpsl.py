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

from intelligence.datafeeds.binance import fetch_klines
from intelligence.tp_sl import Bar, simulate_tp_sl

from .db.base import dispose_engine
from .db.repositories import SqlAlchemyRepository
from .settings import get_settings

FEE_ROUNDTRIP = 0.002  # entry + exit, ~0.1% taker each (optimistic; no slippage)
TP_GRID = [0.005, 0.008, 0.010, 0.012]
SL_GRID = [0.003, 0.005, 0.008]
TP_ONLY_HOLDS = [5, 15, 60]  # minutes — time-exit caps for the no-SL variant
_NO_SL = 10.0  # 1000% → never triggers, so the trade exits on TP or time only


def _dir_adjust(direction: str, raw: float) -> float:
    return -raw if direction == "bearish" else raw


async def _load_trades_with_bars(settings, max_hold_min: int) -> list[dict]:
    """Each confirmed trade + its post-entry 1m bars (fetched once, reused across the grid)."""
    repo = SqlAlchemyRepository()
    trades: list[dict] = []
    try:
        signals = await repo.list_signals(state="TRADE_SIGNAL", limit=10_000_000)
        for s in signals:
            conf = s.confirmation
            if conf is None or conf.price_at_confirm is None or conf.confirmed_at is None:
                continue
            start_ms = int(conf.confirmed_at.timestamp() * 1000)
            end_ms = start_ms + (max_hold_min + 2) * 60 * 1000
            rows = await asyncio.to_thread(
                fetch_klines,
                s.instrument,
                "1m",
                start_ms,
                end_ms,
                base_url=settings.binance_base_url,
                pause=0.0,
            )
            bars = [Bar(r["high"], r["low"], r["close"]) for r in rows if r["open_time"] >= start_ms]
            if not bars:
                continue
            o = s.outcome or {}
            r5 = o.get("5m")
            base5 = _dir_adjust(s.direction, r5) if isinstance(r5, (int, float)) else None
            trades.append(
                {
                    "entry": conf.price_at_confirm,
                    "direction": s.direction,
                    "event_type": s.event_type,
                    "bars": bars,
                    "base5": base5,
                }
            )
    finally:
        await dispose_engine()
    return trades


def _sweep(trades: list[dict], tp: float, sl: float, max_hold_bars: int, same_bar: str = "sl") -> dict:
    total = 0.0
    reasons = {"tp": 0, "sl": 0, "time": 0}
    for t in trades:
        r = simulate_tp_sl(
            t["bars"], t["entry"], t["direction"], tp=tp, sl=sl,
            max_hold_bars=max_hold_bars, same_bar=same_bar,
        )
        total += r.ret
        reasons[r.reason] += 1
    n = len(trades)
    return {"n": n, "gross": total, "net": total - n * FEE_ROUNDTRIP, "reasons": reasons}


def _baseline(trades: list[dict]) -> dict:
    xs = [t["base5"] for t in trades if t["base5"] is not None]
    gross = sum(xs)
    return {"n": len(xs), "gross": gross, "net": gross - len(xs) * FEE_ROUNDTRIP}


def _report(label: str, trades: list[dict], max_hold_bars: int) -> None:
    base = _baseline(trades)
    print(f"\n=== {label}  (n={len(trades)}) ===")
    print(
        f"  baseline fixed-5m exit:   gross {100*base['gross']:+.2f}%   "
        f"net {100*base['net']:+.2f}%"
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
            f"net {100*best['net']:+.2f}%  (tp={rr['tp']} sl={rr['sl']} time={rr['time']})"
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
    print(f"  baseline fixed-5m exit: net {100*base['net']:+.2f}%")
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
            f"net {100*best['net']:+.2f}%  (tp={rr['tp']} time={rr['time']})"
        )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m backend.backtest_tpsl")
    p.add_argument("--max-hold-min", type=int, default=240, help="time-exit cap in minutes (default 4h)")
    args = p.parse_args(argv)

    settings = get_settings()
    print(f"fetching minute klines for confirmed trades (max-hold {args.max_hold_min}m)…")
    trades = asyncio.run(_load_trades_with_bars(settings, args.max_hold_min))
    if not trades:
        print("no confirmed trades with price data found.")
        return 1

    exploit = [t for t in trades if t["event_type"] == "exploit"]

    _report("ALL confirmed", trades, args.max_hold_min)
    if exploit:
        _report("exploit only", exploit, args.max_hold_min)

    # No-SL variant: does locking winners early (without a stop) beat the 5m exit?
    _report_tp_only("ALL confirmed", trades)
    if exploit:
        _report_tp_only("exploit only", exploit)

    print(f"\n(fee {FEE_ROUNDTRIP*100:.1f}% round-trip; TP/SL fills at level, SL-first on same-bar ties)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
