"""ORB paper-trading bot on Alpaca. Real fills settle the spread question.

The backtest of Zarattini/Barbon/Aziz replicated cleanly on commission alone (t=+8.34),
but died once a real NBBO spread was charged (t=-3.37, mean -0.47R). That last number came
from MY spread model, which the user rightly no longer trusts after I got the fixed-cent
version wrong. Paper trading removes me from the calculation: Alpaca fills the orders at
real quotes, and we read the realised R off the actual fill prices.

Alpaca paper fills are, if anything, KINDER than reality — a stop fills near the quote
without the full adverse sweep of a live fast market. So: if this loses in paper, it loses
for real. If it wins in paper, live is somewhat worse. The arbiter is tilted in the
strategy's favour, which is the honest way to run it.

Strategy — the paper's rules, verbatim:
  - Opening range = 09:30-09:35 ET (the first 5-minute candle).
  - Direction fixed by that candle: bullish close -> long only, bearish -> short only.
  - Entry = a stop order at the OR high (long) / OR low (short).
  - Stop loss = entry -/+ 1R, where R = 10% of the 14-day ATR.  There is no take-profit.
  - Exit = market-on-close-ish (15:55 ET) or the stop, whichever comes first.
  - Universe = 15 liquid $200+ names, both directions.

Sizing: a fixed $5,000 notional per position (15 x $5k = $75k, inside $100k cash, no
margin). Position size does not affect R — realised R is (exit-entry)*dir / R_dollars — so
this keeps the account safe while measuring the same unit the backtest used.

Everything is logged to research/data/orb_paper_log.jsonl: every order, every fill with its
actual price, so realised R (spread included) can be compared to the backtest's +0.088R.

Run continuously (tmux/systemd). Reconciles open positions on startup so a restart mid-day
does not double up or strand a position.

    ALPACA_* from .env (paper keys). python research/orb_paper_bot.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from downgrade_walkforward import SP100  # noqa: E402
from stocks_feasibility import _keys  # noqa: E402

ET = ZoneInfo("America/New_York")
PAPER = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"
LOG = os.path.join(os.path.dirname(__file__), "data", "orb_paper_log.jsonl")

UNIVERSE = ["ASML", "CAT", "MSFT", "INTU", "TSLA", "SPOT", "HD", "JPM",
            "ETN", "LIN", "META", "GS", "V", "COST", "AXP"]

# --- strategy 2: idiosyncratic gap-up fade -----------------------------------
# Backtest (2y, S&P100): gap >= +5% with <=3 gappers that day (stock-specific news,
# not a market event) -> short at the open, cover 15:55. +73.9bps/trade gross,
# t=+2.47, walk-forward strengthening, 42/62 symbols positive. Below the Bonferroni
# bar for the cells tried, hence THIS forward test on real fills.
GAP_MIN = 0.05            # +5% open vs prior close
GAP_IDIO_MAX = 3          # more simultaneous gappers = market event, stand aside
GAP_SCAN_START, GAP_SCAN_END = dtime(9, 31), dtime(9, 34)
NOTIONAL = 5_000.0            # dollars per position
ATR_DAYS = 14
STOP_ATR_FRAC = 0.10          # R = 10% of ATR(14)
OR_OPEN, OR_CLOSE = dtime(9, 30), dtime(9, 35)
SETUP_DEADLINE = dtime(9, 45)  # only arm trades in the 09:35-09:45 window; a later start
#                                means the OR breakout already happened, so skip the day
FLATTEN_AT = dtime(15, 55)    # exit before the close auction
POLL_SECS = 20


def now_et() -> datetime:
    return datetime.now(timezone.utc).astimezone(ET)


def log(event: str, **kw) -> None:
    rec = {"t": now_et().isoformat(), "event": event, **kw}
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"{rec['t'][11:19]} {event} {kw}", flush=True)


class Alpaca:
    def __init__(self):
        kid, ksec = _keys()
        self.h = {"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec}
        self.c = httpx.Client(headers=self.h, timeout=30)

    def _req(self, method, base, path, **kw):
        for attempt in range(4):
            try:
                r = self.c.request(method, f"{base}{path}", **kw)
                if r.status_code < 500:
                    return r
            except Exception as exc:
                log("http_error", path=path, err=str(exc))
            time.sleep(2 * (attempt + 1))
        return None

    def clock(self) -> dict:
        r = self._req("GET", PAPER, "/v2/clock")
        return r.json() if r and r.status_code == 200 else {}

    def bars(self, symbol, timeframe, start, end, limit=1000) -> list[dict]:
        r = self._req("GET", DATA, "/v2/stocks/bars", params={
            "symbols": symbol, "timeframe": timeframe, "feed": "sip", "limit": limit,
            "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")})
        if not r or r.status_code != 200:
            return []
        return r.json().get("bars", {}).get(symbol, [])

    def submit(self, **order) -> dict | None:
        r = self._req("POST", PAPER, "/v2/orders", json=order)
        if r and r.status_code in (200, 201):
            return r.json()
        log("order_reject", order=order, code=r.status_code if r else None,
            body=r.text[:200] if r else None)
        return None

    def positions(self) -> list[dict]:
        r = self._req("GET", PAPER, "/v2/positions")
        return r.json() if r and r.status_code == 200 else []

    def orders(self, status="open") -> list[dict]:
        r = self._req("GET", PAPER, "/v2/orders", params={"status": status, "limit": 500})
        return r.json() if r and r.status_code == 200 else []

    def cancel_all(self):
        self._req("DELETE", PAPER, "/v2/orders")

    def close_all(self):
        self._req("DELETE", PAPER, "/v2/positions", params={"cancel_orders": "true"})


def multi_bars(alp: Alpaca, symbols: list[str], timeframe: str,
               start: datetime, end: datetime) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for i in range(0, len(symbols), 100):
        token = None
        while True:
            params = {"symbols": ",".join(symbols[i:i + 100]), "timeframe": timeframe,
                      "feed": "sip", "limit": 10_000,
                      "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
            if token:
                params["page_token"] = token
            r = alp._req("GET", DATA, "/v2/stocks/bars", params=params)
            if not r or r.status_code != 200:
                break
            d = r.json()
            for sym, bars in (d.get("bars") or {}).items():
                out.setdefault(sym, []).extend(bars)
            token = d.get("next_page_token")
            if not token:
                break
    return out


def gap_scan(alp: Alpaca, day) -> dict:
    """09:31: idiosyncratic >=5% gap-ups in the S&P 100 -> short at market, no stop,
    cover at the 15:55 flatten. Returns plan entries keyed 'GAP:SYM'."""
    prior = multi_bars(alp, SP100, "1Day",
                       datetime.combine(day - timedelta(days=7), dtime(0, 0), tzinfo=ET)
                       .astimezone(timezone.utc),
                       datetime.combine(day, dtime(0, 1), tzinfo=ET).astimezone(timezone.utc))
    o_start = datetime.combine(day, dtime(9, 30), tzinfo=ET).astimezone(timezone.utc)
    opens = multi_bars(alp, SP100, "1Min", o_start, o_start + timedelta(minutes=1))

    gaps = {}
    for sym in SP100:
        pb, ob = prior.get(sym), opens.get(sym)
        if not pb or not ob:
            continue
        prev_close = pb[-1]["c"]
        if prev_close <= 0:
            continue
        gaps[sym] = ob[0]["o"] / prev_close - 1
    big = {s: g for s, g in gaps.items() if abs(g) >= GAP_MIN}
    ups = {s: g for s, g in big.items() if g > 0}
    log("gap_scan", total=len(gaps), gappers=len(big), ups=len(ups),
        detail={s: round(100 * g, 2) for s, g in big.items()})
    if not ups:
        return {}
    if len(big) > GAP_IDIO_MAX:
        log("gap_skip_systemic", gappers=len(big))
        return {}

    plan = {}
    for sym, g in ups.items():
        px = opens[sym][0]["o"]
        qty = max(1, round(NOTIONAL / px))
        order = alp.submit(symbol=sym, qty=qty, side="sell", type="market",
                           time_in_force="day")
        if order:
            plan[f"GAP:{sym}"] = {"symbol": sym, "dir": "sell", "qty": qty,
                                  "type": "gap", "gap_pct": round(100 * g, 2),
                                  "ref_open": px, "R": None, "stop_placed": True}
            log("gap_short", symbol=sym, gap_pct=round(100 * g, 2), qty=qty,
                ref_open=px)
    return plan


def atr14(alp: Alpaca, symbol: str, asof: datetime) -> float | None:
    daily = alp.bars(symbol, "1Day", asof - timedelta(days=40), asof, limit=40)
    if len(daily) < ATR_DAYS + 1:
        return None
    trs = []
    for i in range(1, len(daily)):
        a, b = daily[i - 1], daily[i]
        trs.append(max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])))
    return sum(trs[-ATR_DAYS:]) / ATR_DAYS


def opening_range(alp: Alpaca, symbol: str, day) -> dict | None:
    start = datetime.combine(day, OR_OPEN, tzinfo=ET).astimezone(timezone.utc)
    end = datetime.combine(day, OR_CLOSE, tzinfo=ET).astimezone(timezone.utc)
    bars = alp.bars(symbol, "1Min", start, end + timedelta(minutes=1))
    orb = [b for b in bars
           if OR_OPEN <= datetime.fromisoformat(b["t"].replace("Z", "+00:00"))
           .astimezone(ET).time() < OR_CLOSE]
    if not orb:
        return None
    return {"o": orb[0]["o"], "c": orb[-1]["c"],
            "h": max(b["h"] for b in orb), "l": min(b["l"] for b in orb)}


def setup_day(alp: Alpaca, day, skip: set | None = None) -> dict:
    """After the OR closes: place a stop-entry order per symbol. Returns the plan.
    `skip`: symbols already shorted by the gap fade — an ORB buy-stop on the same name
    would net against the short and corrupt both records."""
    plan = {}
    asof = datetime.combine(day, OR_CLOSE, tzinfo=ET).astimezone(timezone.utc)
    for sym in UNIVERSE:
        if skip and sym in skip:
            log("skip", symbol=sym, reason="gap position open")
            continue
        orb = opening_range(alp, sym, day)
        atr = atr14(alp, sym, asof)
        if not orb or not atr or atr <= 0:
            log("skip", symbol=sym, reason="no OR or ATR")
            continue
        bullish = orb["c"] > orb["o"]
        bearish = orb["c"] < orb["o"]
        if not (bullish or bearish):
            log("skip", symbol=sym, reason="doji OR")
            continue
        direction = "buy" if bullish else "sell"
        level = orb["h"] if bullish else orb["l"]
        R = STOP_ATR_FRAC * atr
        qty = max(1, round(NOTIONAL / level))
        order = alp.submit(symbol=sym, qty=qty, side=direction, type="stop",
                           stop_price=round(level, 2), time_in_force="day")
        if order:
            plan[sym] = {"dir": direction, "level": level, "R": R, "qty": qty,
                         "entry_order": order["id"], "atr": atr, "or": orb,
                         "stop_placed": False}
            log("entry_order", symbol=sym, dir=direction, level=round(level, 2),
                R=round(R, 3), qty=qty, atr=round(atr, 3))
    return plan


def manage(alp: Alpaca, plan: dict, day) -> None:
    """Poll until FLATTEN_AT: on an entry fill place the 1R stop; then flatten everything."""
    while now_et().time() < FLATTEN_AT and now_et().date() == day:
        positions = {p["symbol"]: p for p in alp.positions()}
        for key, st in plan.items():
            if st["stop_placed"]:
                continue
            sym = st.get("symbol", key)
            pos = positions.get(sym)
            if not pos:
                continue
            entry = float(pos["avg_entry_price"])
            qty = abs(int(float(pos["qty"])))
            if st["dir"] == "buy":       # long: protective sell-stop below
                stop_px = round(entry - st["R"], 2)
                side = "sell"
            else:                        # short: protective buy-stop above
                stop_px = round(entry + st["R"], 2)
                side = "buy"
            o = alp.submit(symbol=sym, qty=qty, side=side, type="stop",
                           stop_price=stop_px, time_in_force="day")
            if o:
                st["stop_placed"] = True
                st["entry_fill"] = entry
                st["stop_order"] = o["id"]
                log("filled_and_stopped", symbol=sym, entry_fill=entry,
                    stop=stop_px, qty=qty)
        time.sleep(POLL_SECS)

    # end of day: cancel resting orders, flatten, then read realised fills
    log("flatten_start")
    alp.cancel_all()
    time.sleep(2)
    alp.close_all()
    time.sleep(5)
    record_results(alp, plan, day)


def excursions(alp: Alpaca, symbol: str, t_in: str, t_out: str,
               entry_px: float, d: int) -> tuple[float | None, float | None]:
    """MFE/MAE in bps between the entry and exit fills, from 1-min bars.
    Alpaca has no native MFE/MAE; this derives it. Sign-adjusted: favorable >= 0."""
    try:
        a = datetime.fromisoformat(t_in.replace("Z", "+00:00"))
        b = datetime.fromisoformat(t_out.replace("Z", "+00:00"))
    except Exception:
        return None, None
    bars = alp.bars(symbol, "1Min", a, b + timedelta(minutes=1))
    if not bars:
        return None, None
    mfe = mae = 0.0
    for bb in bars:
        mfe = max(mfe, d * ((bb["h"] if d > 0 else bb["l"]) - entry_px) / entry_px)
        mae = min(mae, d * ((bb["l"] if d > 0 else bb["h"]) - entry_px) / entry_px)
    return round(1e4 * mfe, 1), round(1e4 * mae, 1)


def record_results(alp: Alpaca, plan: dict, day) -> None:
    """Pull the day's closed orders and log realised R per symbol (spread included)."""
    start = datetime.combine(day, OR_OPEN, tzinfo=ET).astimezone(timezone.utc)
    fills = {}
    for o in alp.orders(status="closed"):
        if o.get("filled_at") and o.get("filled_avg_price"):
            fills.setdefault(o["symbol"], []).append({
                "side": o["side"], "px": float(o["filled_avg_price"]),
                "qty": float(o["filled_qty"]), "at": o["filled_at"]})
    for key, st in plan.items():
        sym = st.get("symbol", key)
        legs = sorted(fills.get(sym, []), key=lambda x: x["at"])
        if len(legs) < 2:
            log("result", symbol=sym, kind=st.get("type", "orb"),
                status="no_round_trip", legs=len(legs))
            continue
        entry_px = legs[0]["px"]
        exit_px = legs[-1]["px"]
        d = 1 if st["dir"] == "buy" else -1
        mfe, mae = excursions(alp, sym, legs[0]["at"], legs[-1]["at"], entry_px, d)
        if st.get("type") == "gap":
            ret = d * (exit_px - entry_px) / entry_px
            log("result", symbol=sym, kind="gap", dir=st["dir"], entry=entry_px,
                exit=exit_px, gap_pct=st.get("gap_pct"),
                ret_bps=round(1e4 * ret, 1), mfe_bps=mfe, mae_bps=mae,
                open_slip=round(d * (entry_px - st["ref_open"]), 4))
        else:
            realised_R = d * (exit_px - entry_px) / st["R"]
            mfe_R = round(mfe / 1e4 * entry_px / st["R"], 2) if mfe is not None else None
            mae_R = round(mae / 1e4 * entry_px / st["R"], 2) if mae is not None else None
            log("result", symbol=sym, kind="orb", dir=st["dir"], entry=entry_px,
                exit=exit_px, R_dollars=round(st["R"], 4),
                realised_R=round(realised_R, 3), mfe_R=mfe_R, mae_R=mae_R,
                or_level=round(st["level"], 2),
                entry_slip=round(d * (entry_px - st["level"]), 4))


def main() -> int:
    alp = Alpaca()
    log("boot", universe=UNIVERSE, notional=NOTIONAL)
    # startup reconcile: never inherit a stranded position
    if alp.positions():
        log("reconcile_flatten", n=len(alp.positions()))
        alp.close_all()

    traded_today = None
    gap_day = None
    gap_plan: dict = {}
    while True:
        clk = alp.clock()
        et = now_et()
        if clk.get("is_open"):
            # strategy 2 first: gap fade fires at 09:31, before the OR closes
            if gap_day != et.date() and GAP_SCAN_START <= et.time() < GAP_SCAN_END:
                gap_day = et.date()
                gap_plan = gap_scan(alp, et.date())
            # strategy 1: ORB, armed only inside 09:35-09:45. A later boot means the
            # breakout is long past — skip the day cleanly.
            if traded_today != et.date():
                if OR_CLOSE <= et.time() < SETUP_DEADLINE:
                    traded_today = et.date()
                    log("day_start", date=et.date().isoformat())
                    skip = {st["symbol"] for st in gap_plan.values()}
                    plan = setup_day(alp, et.date(), skip=skip)
                    merged = {**gap_plan, **plan}
                    if merged:
                        manage(alp, merged, et.date())
                    gap_plan = {}
                    log("day_done", date=et.date().isoformat())
                elif et.time() >= SETUP_DEADLINE:
                    traded_today = et.date()
                    log("window_missed", date=et.date().isoformat(),
                        now=et.strftime("%H:%M"))
                    if gap_plan:
                        # gap shorts exist but the ORB manage loop will not run:
                        # manage them alone so they still get flattened + recorded
                        manage(alp, dict(gap_plan), et.date())
                        gap_plan = {}
        time.sleep(30)


if __name__ == "__main__":
    sys.exit(main())
