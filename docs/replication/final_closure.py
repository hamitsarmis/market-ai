#!/usr/bin/env python3
"""Final closure checks for the replication audit.

Post-seal targeted checks:
- H5 cash-equity downgrade walk-forward using the existing 2y news cache.
- H7 cash/perp early pre-market proxy validation on overlapping recent history.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import statistics
from pathlib import Path
from typing import Any

import requests


ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "docs" / "replication" / ".cache-final"
CACHE.mkdir(exist_ok=True)
UTC = dt.timezone.utc
ET = dt.timezone(dt.timedelta(hours=-4))
FEE = 0.0005
TP_GRID = [0.005, 0.008, 0.012, 0.020]
SL_GRID = [0.003, 0.005, 0.008, 0.012]

NEUTRAL_TARGETS = re.compile(
    r"\bto\s+(neutral|hold|market\s*perform|equal[- ]weight|sector\s*perform|in[- ]line|peer\s*perform)\b",
    re.I,
)
DOWNGRADE_RE = re.compile(r"\b(downgrade[sd]?|cuts? (to )?(sell|underweight|underperform))\b", re.I)


def parse_ts(s: str) -> dt.datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return dt.datetime.fromisoformat(s).astimezone(UTC)


def iso_z(t: dt.datetime) -> str:
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z")


def cache_path(prefix: str, payload: Any) -> Path:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return CACHE / f"{prefix}-{hashlib.sha1(raw).hexdigest()}.json"


def http_json(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    payload = {"url": url, "params": params or {}, "headers": sorted((headers or {}).keys())}
    path = cache_path("http", payload)
    if path.exists():
        return json.loads(path.read_text())
    for attempt in range(6):
        r = requests.get(url, params=params, headers=headers, timeout=30)
        if r.status_code in (429, 500, 502, 503, 504):
            import time

            time.sleep(2 + attempt * 3)
            continue
        r.raise_for_status()
        data = r.json()
        path.write_text(json.dumps(data))
        return data
    r.raise_for_status()
    raise RuntimeError("unreachable")


def load_env_keys() -> dict[str, str]:
    vals: dict[str, str] = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            vals[k] = v.strip().strip('"').strip("'")
    return {
        "APCA-API-KEY-ID": vals["ALPACA_API_KEY_ID"],
        "APCA-API-SECRET-KEY": vals["ALPACA_API_SECRET_KEY"],
    }


def equity_perps() -> dict[str, dt.datetime]:
    data = http_json("https://fapi.binance.com/fapi/v1/exchangeInfo")
    out = {}
    for s in data["symbols"]:
        if s.get("underlyingType") == "EQUITY" and s.get("status") == "TRADING":
            out[s["symbol"].removesuffix("USDT")] = dt.datetime.fromtimestamp(s["onboardDate"] / 1000, UTC)
    return out


def alpaca_bars(symbol: str, start: dt.datetime, end: dt.datetime, headers: dict[str, str]) -> list[dict[str, Any]]:
    rows = []
    token = None
    while True:
        params = {
            "symbols": symbol,
            "timeframe": "1Min",
            "start": iso_z(start),
            "end": iso_z(end),
            "feed": "sip",
            "limit": 10000,
        }
        if token:
            params["page_token"] = token
        data = http_json("https://data.alpaca.markets/v2/stocks/bars", params, headers)
        rows.extend(data.get("bars", {}).get(symbol, []))
        token = data.get("next_page_token")
        if not token:
            return rows


def binance_fapi_klines(symbol: str, start: dt.datetime, end: dt.datetime) -> list[list[Any]]:
    return http_json(
        "https://fapi.binance.com/fapi/v1/klines",
        {
            "symbol": symbol,
            "interval": "1m",
            "startTime": int(start.timestamp() * 1000),
            "endTime": int(end.timestamp() * 1000),
            "limit": 1000,
        },
    )


def is_intraday(t: dt.datetime) -> bool:
    e = t.astimezone(ET)
    if e.weekday() >= 5:
        return False
    mins = e.hour * 60 + e.minute
    return (9 * 60 + 30) <= mins <= (15 * 60)


def classify_downgrade(headline: str) -> bool:
    return bool(DOWNGRADE_RE.search(headline)) and not NEUTRAL_TARGETS.search(headline)


def sim_tpsl(bars: list[dict[str, Any]], entry: float, direction: int, tp: float, sl: float) -> float:
    # Exits begin after the entry bar to avoid collecting pre-entry high/low.
    for b in bars[1:]:
        h, l = float(b["h"]), float(b["l"])
        fav = (h - entry) / entry if direction > 0 else (entry - l) / entry
        adv = (l - entry) / entry if direction > 0 else (entry - h) / entry
        if adv <= -sl:
            return -sl
        if fav >= tp:
            return tp
    return direction * (float(bars[-1]["c"]) - entry) / entry


def stats(vals: list[float]) -> dict[str, float]:
    net = [v - FEE for v in vals]
    wins = [v for v in net if v > 0]
    losses = [-v for v in net if v < 0]
    return {
        "n": len(vals),
        "sum": sum(net),
        "mean": statistics.fmean(net) if net else 0.0,
        "win": len(wins) / len(net) if net else 0.0,
        "pf": sum(wins) / sum(losses) if losses and sum(losses) else math.inf,
    }


def h5_walkforward(headers: dict[str, str], tickers: set[str]) -> str:
    news = json.loads((ROOT / "research" / ".cache_news_2yr.json").read_text())
    candidates = []
    for item in news:
        syms = [s for s in item.get("symbols", []) if s in tickers]
        if not syms or len(item.get("symbols", [])) > 3:
            continue
        t0 = parse_ts(item["created_at"])
        if is_intraday(t0) and classify_downgrade(item.get("headline", "")):
            candidates.append((t0, syms[0], item["headline"]))
    candidates.sort()

    trades = []
    for t0, sym, _headline in candidates:
        entry_t = t0 + dt.timedelta(seconds=15)
        bars = [b for b in alpaca_bars(sym, entry_t, entry_t + dt.timedelta(minutes=65), headers) if parse_ts(b["t"]) >= entry_t]
        if len(bars) < 6:
            continue
        entry = float(bars[0]["o"])
        if entry <= 5:
            continue
        close5 = float(bars[min(4, len(bars) - 1)]["c"])
        rec = {"t": t0, "baseline": -1 * (close5 - entry) / entry, "grid": {}}
        for tp in TP_GRID:
            for sl in SL_GRID:
                rec["grid"][(tp, sl)] = sim_tpsl(bars[:61], entry, -1, tp, sl)
        trades.append(rec)

    mid = len(trades) // 2
    train, test = trades[:mid], trades[mid:]
    train_scores = {
        cell: stats([tr["grid"][cell] for tr in train])["sum"]
        for cell in [(tp, sl) for tp in TP_GRID for sl in SL_GRID]
    }
    best = max(train_scores, key=train_scores.get)
    train_stat = stats([tr["grid"][best] for tr in train])
    test_stat = stats([tr["grid"][best] for tr in test])
    all_base = stats([tr["baseline"] for tr in trades])
    test_base = stats([tr["baseline"] for tr in test])
    return "\n".join(
        [
            "## H5 Cash-Equity Downgrade Walk-Forward",
            "",
            f"Candidates from `research/.cache_news_2yr.json`: {len(candidates)} intraday downgrade headlines; usable trades: {len(trades)}.",
            f"Unfitted 5-minute baseline, all usable trades: n={all_base['n']}, net={100*all_base['sum']:+.2f}%, PF={all_base['pf']:.2f}.",
            f"Fitted first-half cell: TP {100*best[0]:.1f}% / SL {100*best[1]:.1f}%.",
            f"Train result on fitted cell: n={train_stat['n']}, net={100*train_stat['sum']:+.2f}%, PF={train_stat['pf']:.2f}.",
            f"Out-of-sample second half on fitted cell: n={test_stat['n']}, net={100*test_stat['sum']:+.2f}%, PF={test_stat['pf']:.2f}.",
            f"Second-half unfitted 5-minute baseline: n={test_base['n']}, net={100*test_base['sum']:+.2f}%, PF={test_base['pf']:.2f}.",
        ]
    )


def corr(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sx / sy if sx and sy else None


def h7_proxy(headers: dict[str, str], onboard: dict[str, dt.datetime]) -> str:
    symbols = [s for s in ["AMD", "NVDA", "TSLA", "AAPL", "MSFT", "META", "GOOGL", "AMZN", "INTC", "MU", "COIN", "PLTR"] if s in onboard]
    end_day = dt.date(2026, 7, 8)
    start_day = end_day - dt.timedelta(days=60)
    rows = []
    for sym in symbols:
        d = start_day
        while d <= end_day:
            if d.weekday() < 5:
                t4 = dt.datetime(d.year, d.month, d.day, 4, 0, tzinfo=ET).astimezone(UTC)
                t7 = dt.datetime(d.year, d.month, d.day, 7, 0, tzinfo=ET).astimezone(UTC)
                if t4 >= onboard[sym]:
                    cash = alpaca_bars(sym, t4, t7 + dt.timedelta(minutes=1), headers)
                    perp = binance_fapi_klines(sym + "USDT", t4, t7 + dt.timedelta(minutes=1))
                    cash_by = {parse_ts(b["t"]).replace(second=0, microsecond=0): b for b in cash}
                    perp_by = {dt.datetime.fromtimestamp(int(k[0]) / 1000, UTC): k for k in perp}
                    if t4 in cash_by and t7 in cash_by and t4 in perp_by and t7 in perp_by:
                        cash_ret = float(cash_by[t7]["o"]) / float(cash_by[t4]["o"]) - 1
                        perp_ret = float(perp_by[t7][1]) / float(perp_by[t4][1]) - 1
                        rows.append((sym, d.isoformat(), cash_ret, perp_ret))
            d += dt.timedelta(days=1)
    xs = [r[2] for r in rows]
    ys = [r[3] for r in rows]
    c = corr(xs, ys)
    sign = sum(1 for _, _, x, y in rows if x * y > 0) / len(rows) if rows else 0.0
    mae = statistics.fmean([abs(x - y) for _, _, x, y in rows]) if rows else 0.0
    by_sym = []
    for sym in symbols:
        sub = [(x, y) for s, _, x, y in rows if s == sym]
        if len(sub) >= 5:
            cs = corr([x for x, _ in sub], [y for _, y in sub])
            sg = sum(1 for x, y in sub if x * y > 0) / len(sub)
            by_sym.append(f"- {sym}: n={len(sub)}, corr={cs:.3f}, sign agreement={sg:.1%}")
    return "\n".join(
        [
            "## H7 Cash/Perp Proxy Validation",
            "",
            f"Window: 2026-05-09 through 2026-07-08, 04:00-07:00 ET, symbols with Binance equity perps and overlapping Alpaca SIP bars.",
            f"Paired symbol-days: {len(rows)} across {len(set(r[0] for r in rows))} symbols.",
            f"Cash/perp early-move correlation: {c:.3f}.",
            f"Cash/perp sign agreement: {sign:.1%}.",
            f"Mean absolute cash-vs-perp return difference: {100*mae:.3f}%.",
            "",
            *by_sym,
        ]
    )


def main() -> int:
    headers = load_env_keys()
    onboard = equity_perps()
    text = [
        "# Final Closure Checks",
        "",
        f"Run at {iso_z(dt.datetime.now(UTC))}.",
        "",
        h5_walkforward(headers, set(onboard)),
        "",
        h7_proxy(headers, onboard),
        "",
        "## H2 Historical Order-Book Depth",
        "",
        "Historical Binance order-book snapshots for the exploit entry minutes are not available from the free endpoints used in this audit. Current order-book depth would not answer the historical capacity question. The completed capacity check therefore remains bounded by entry-minute quote volume and zero-trade-minute filters.",
        "",
        "## H5 Future Perp History",
        "",
        "No script can create pre-listing Binance equity-perp history. The venue-valid H5 answer remains pending more live history unless the execution venue changes to cash equities.",
        "",
    ]
    out = ROOT / "docs" / "replication" / "FINAL-CLOSURE.md"
    out.write_text("\n".join(text))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
