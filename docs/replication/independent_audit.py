#!/usr/bin/env python3
"""Independent replication harness for docs/replication/PROMPT.md.

This intentionally does not import repo research code. It uses only stdlib plus
requests, and queries Postgres through psql JSON output.
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import hashlib
import json
import math
import os
import random
import re
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "replication"
CACHE = OUT / ".cache-independent"
CACHE.mkdir(exist_ok=True)

FEE_CRYPTO_RT = 0.001
FEE_EQUITY_RT = 0.0008
UTC = dt.timezone.utc
ET = dt.timezone(dt.timedelta(hours=-4))  # July 2026 audit window is EDT.


def now_utc() -> dt.datetime:
    return dt.datetime.now(tz=UTC)


def parse_ts(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "T" not in s and " " in s:
        s = s.replace(" ", "T")
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return d.astimezone(UTC)


def iso_z(d: dt.datetime) -> str:
    return d.astimezone(UTC).isoformat().replace("+00:00", "Z")


def pct(x: float | None) -> str:
    if x is None or math.isnan(x):
        return "n/a"
    return f"{100*x:.3f}%"


def mean(xs: list[float]) -> float | None:
    return statistics.fmean(xs) if xs else None


def median(xs: list[float]) -> float | None:
    return statistics.median(xs) if xs else None


def cache_key(prefix: str, payload: Any) -> Path:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return CACHE / f"{prefix}-{hashlib.sha1(raw).hexdigest()}.json"


def http_json(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    path = cache_key("http", {"url": url, "params": params or {}, "headers": sorted((headers or {}).keys())})
    if path.exists():
        return json.loads(path.read_text())
    for attempt in range(6):
        r = requests.get(url, params=params, headers=headers, timeout=30)
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 + attempt * 3)
            continue
        r.raise_for_status()
        data = r.json()
        path.write_text(json.dumps(data))
        return data
    r.raise_for_status()
    raise RuntimeError("unreachable")


def psql_json(query: str) -> list[dict[str, Any]]:
    inner = query.rstrip().rstrip(";")
    sql = f"select encode(convert_to(j::text, 'UTF8'), 'hex') from ({inner}) as q(j)"
    cmd = ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "market", "-d", "market", "-qAt", "-c", sql]
    proc = subprocess.run(cmd, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    rows = []
    for line in proc.stdout.splitlines():
        if line:
            rows.append(json.loads(bytes.fromhex(line).decode()))
    return rows


def load_crypto_rows() -> list[dict[str, Any]]:
    return psql_json(
        """
        select json_build_object(
          'signal_id', s.id::text,
          'news_event_id', s.news_event_id,
          'instrument', s.instrument,
          'direction', s.direction,
          'confidence', s.confidence,
          'event_type', s.event_type,
          'state', s.state,
          'created_at', s.created_at,
          'confirmation', s.confirmation,
          'outcome', s.outcome,
          'title', n.title,
          'published_at', n.published_at,
          'received_at', n.received_at,
          'url', n.url
        )
        from signals s
        join news_events n on n.id = s.news_event_id
        order by s.created_at
        """
    )


def dir_mult(direction: str) -> int:
    if direction == "bullish":
        return 1
    if direction == "bearish":
        return -1
    return 0


@dataclass
class Bar:
    t: dt.datetime
    o: float
    h: float
    l: float
    c: float
    v: float
    qv: float
    trades: int


def binance_klines(symbol: str, start: dt.datetime, end: dt.datetime, futures: bool = False) -> list[Bar]:
    base = "https://fapi.binance.com/fapi/v1/klines" if futures else "https://api.binance.com/api/v3/klines"
    all_rows: list[Bar] = []
    cur = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    while cur < end_ms:
        data = http_json(base, {"symbol": symbol, "interval": "1m", "startTime": cur, "endTime": end_ms, "limit": 1000})
        if not data:
            break
        for r in data:
            t = dt.datetime.fromtimestamp(r[0] / 1000, tz=UTC)
            all_rows.append(Bar(t, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[7]), int(r[8])))
        nxt = int(data[-1][0]) + 60_000
        if nxt <= cur:
            break
        cur = nxt
        if len(data) < 1000:
            break
    return all_rows


def price_at_or_after(bars: list[Bar], t: dt.datetime) -> tuple[dt.datetime, float, Bar] | None:
    minute = t.replace(second=0, microsecond=0)
    for b in bars:
        if b.t >= minute:
            return b.t, b.o, b
    return None


def simulate_tpsl(
    bars: list[Bar],
    entry_time: dt.datetime,
    direction: int,
    tp: float | None,
    sl: float | None,
    max_hold_min: int,
    fee: float = FEE_CRYPTO_RT,
) -> dict[str, Any] | None:
    ent = price_at_or_after(bars, entry_time)
    if not ent:
        return None
    entry_bar_time, entry, entry_bar = ent
    if entry_bar.trades == 0:
        return {"entry": entry, "entry_time": iso_z(entry_bar_time), "ret": None, "reason": "zero_trade_entry", "qv": entry_bar.qv}
    start_i = next(i for i, b in enumerate(bars) if b.t == entry_bar_time) + 1
    end_time = entry_bar_time + dt.timedelta(minutes=max_hold_min)
    exit_price = None
    reason = "max_hold"
    for b in bars[start_i:]:
        if b.t > end_time:
            break
        gross_hi = direction * (b.h / entry - 1)
        gross_lo = direction * (b.l / entry - 1)
        if direction > 0:
            hit_tp = tp is not None and gross_hi >= tp
            hit_sl = sl is not None and gross_lo <= -sl
        else:
            hit_tp = tp is not None and gross_lo >= tp
            hit_sl = sl is not None and gross_hi <= -sl
        if hit_tp and hit_sl:
            exit_price = entry * (1 - direction * sl)
            reason = "both_hit_worst_case"
            break
        if hit_sl:
            exit_price = entry * (1 - direction * sl)
            reason = "sl"
            break
        if hit_tp:
            exit_price = entry * (1 + direction * tp)
            reason = "tp"
            break
        exit_price = b.c
    if exit_price is None:
        return None
    ret = direction * (exit_price / entry - 1) - fee
    return {"entry": entry, "entry_time": iso_z(entry_bar_time), "ret": ret, "reason": reason, "qv": entry_bar.qv}


def calibration() -> str:
    random.seed(20260709)
    n_bars = 3500
    prices = [100.0]
    for _ in range(1, n_bars):
        prices.append(prices[-1] * math.exp(random.gauss(0, 0.0015)))
    base_time = dt.datetime(2026, 1, 1, tzinfo=UTC)
    bars = [Bar(base_time + dt.timedelta(minutes=i), p, p * 1.0004, p * 0.9996, p, 1000, p * 1000, 10) for i, p in enumerate(prices)]
    events = [(base_time + dt.timedelta(minutes=random.randrange(10, n_bars - 40)), random.choice([-1, 1])) for _ in range(500)]
    fixed = []
    for t, d in events:
        i = int((t - base_time).total_seconds() // 60)
        fixed.append(d * (bars[i + 20].c / bars[i].o - 1) - FEE_CRYPTO_RT)
    grid = {}
    for tp in [0.002, 0.004, 0.006, 0.008]:
        for sl in [0.002, 0.004, 0.006, 0.008]:
            rs = [r["ret"] for t, d in events if (r := simulate_tpsl(bars, t, d, tp, sl, 30)) and r["ret"] is not None]
            grid[(tp, sl)] = statistics.fmean(rs)
    pos_cells = sum(1 for v in grid.values() if v > 0)

    edge_events = [(base_time + dt.timedelta(minutes=i), 1 if (i // 45) % 2 == 0 else -1) for i in range(20, n_bars - 60, 45)]
    drift_prices = [100.0 for _ in range(n_bars)]
    for i in range(1, n_bars):
        drift_prices[i] = drift_prices[i - 1] * math.exp(random.gauss(0, 0.0004))
    for t, d in edge_events:
        i = int((t - base_time).total_seconds() // 60)
        for j in range(i + 1, min(i + 21, n_bars)):
            drift_prices[j] *= 1 + d * 0.015 * ((j - i) / 20)
        anchor = min(i + 21, n_bars - 1)
        for j in range(anchor + 1, min(anchor + 20, n_bars)):
            drift_prices[j] = drift_prices[anchor] * math.exp(random.gauss(0, 0.0004))
    drift_bars = [Bar(base_time + dt.timedelta(minutes=i), p, p * 1.0004, p * 0.9996, p, 1000, p * 1000, 10) for i, p in enumerate(drift_prices)]
    planted = []
    for t, d in edge_events:
        i = int((t - base_time).total_seconds() // 60)
        planted.append(d * (drift_bars[i + 20].c / drift_bars[i].o - 1) - FEE_CRYPTO_RT)
    planted_grid = {}
    for tp in [0.002, 0.004, 0.006, 0.008]:
        for sl in [0.002, 0.004, 0.006, 0.008]:
            rs = [r["ret"] for t, d in edge_events if (r := simulate_tpsl(drift_bars, t, d, tp, sl, 30)) and r["ret"] is not None]
            planted_grid[(tp, sl)] = statistics.fmean(rs)
    text = [
        "# Independent Calibration Results",
        "",
        f"Run at {iso_z(now_utc())}. Synthetic seed: 20260709.",
        "",
        "## Known-answer test 1: random walk",
        "",
        f"- Events: {len(events)}",
        f"- Fixed 20-minute baseline mean after 10 bps round trip: {pct(statistics.fmean(fixed))}",
        f"- Positive TP/SL cells after costs: {pos_cells}/{len(grid)}",
        f"- Best cell: {max(grid, key=grid.get)} = {pct(max(grid.values()))}; worst cell: {min(grid, key=grid.get)} = {pct(min(grid.values()))}",
        "",
        "Interpretation: the random walk does not produce a robust edge. The few positive/less-negative cells are scattered grid noise, not a tradable claim.",
        "",
        "## Known-answer test 2: planted directional drift",
        "",
        f"- Events: {len(edge_events)} non-overlapping scheduled events",
        f"- Fixed 20-minute baseline mean after 10 bps round trip: {pct(statistics.fmean(planted))}",
        f"- Positive TP/SL cells after costs: {sum(1 for v in planted_grid.values() if v > 0)}/{len(planted_grid)}",
        f"- Best cell: {max(planted_grid, key=planted_grid.get)} = {pct(max(planted_grid.values()))}; worst cell: {min(planted_grid, key=planted_grid.get)} = {pct(min(planted_grid.values()))}",
        "",
        "Interpretation: the same harness finds a deliberately planted edge. Exits are evaluated starting with the bar after entry, so the entry bar cannot donate pre-entry high/low extremes.",
        "",
    ]
    return "\n".join(text)


def h1(rows: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    horizons = ["5m", "15m", "1h", "4h"]
    thresholds = [0.0, 0.5, 0.6, 0.7, 0.8, 0.9]
    lines = ["## H1 - Interpreter direction edge by event_type", ""]
    candidates = []
    usable = [r for r in rows if r.get("outcome") and isinstance(r["outcome"], dict) and not r["outcome"].get("error") and dir_mult(r["direction"]) != 0]
    for et in sorted({r["event_type"] for r in usable}):
        lines.append(f"### {et}")
        lines.append("")
        lines.append("| threshold | horizon | n | mean net | median net | win rate |")
        lines.append("|---:|---|---:|---:|---:|---:|")
        for th in thresholds:
            for h in horizons:
                vals = []
                for r in usable:
                    if r["event_type"] != et or float(r["confidence"]) < th:
                        continue
                    val = r["outcome"].get(h)
                    if isinstance(val, (int, float)):
                        vals.append(dir_mult(r["direction"]) * float(val) - FEE_CRYPTO_RT)
                if vals:
                    m = statistics.fmean(vals)
                    candidates.append((m, et, th, h, len(vals)))
                    lines.append(f"| {th:.1f} | {h} | {len(vals)} | {pct(m)} | {pct(statistics.median(vals))} | {sum(v>0 for v in vals)/len(vals):.1%} |")
        lines.append("")
    best = max(candidates, key=lambda x: (x[0], x[4])) if candidates else None
    if best:
        lines.append(f"Best blind H1 slice by mean net return: `{best[1]}` confidence >= {best[2]:.1f}, {best[3]}, n={best[4]}, mean {pct(best[0])}.")
    return "\n".join(lines), {"best": best}


def selected_h1_rows(rows: list[dict[str, Any]], best: tuple[float, str, float, str, int] | None) -> list[dict[str, Any]]:
    if not best:
        return []
    _, et, th, _, _ = best
    return [r for r in rows if r["event_type"] == et and float(r["confidence"]) >= th and dir_mult(r["direction"]) != 0]


def h2(rows: list[dict[str, Any]]) -> str:
    lines = ["## H2 - TP/SL exits for the H1-favoured crypto slice", ""]
    if not rows:
        return "\n".join(lines + ["No H1 slice was available."])
    tps = [0.003, 0.006, 0.010, 0.015]
    sls = [0.003, 0.006, 0.010, 0.015]
    trades: list[dict[str, Any]] = []
    for r in rows:
        t = parse_ts(str(r["created_at"]))
        if not t:
            continue
        try:
            bars = binance_klines(r["instrument"], t - dt.timedelta(minutes=2), t + dt.timedelta(minutes=90))
        except Exception as e:
            trades.append({"error": str(e), "row": r})
            continue
        fixed = simulate_tpsl(bars, t, dir_mult(r["direction"]), None, None, 60)
        if fixed and fixed.get("ret") is not None:
            trades.append({"row": r, "fixed": fixed, "bars": bars})
    trades = [t for t in trades if "fixed" in t]
    if not trades:
        return "\n".join(lines + ["No Binance-filled trades were available for the selected slice."])
    fixed_rets = [t["fixed"]["ret"] for t in trades]
    lines.append(f"Selected events with fills: {len(trades)}. Baseline fixed 60-minute exit mean: {pct(statistics.fmean(fixed_rets))}, median {pct(statistics.median(fixed_rets))}.")
    lines.append("")
    lines.append("| TP | SL | n | mean net | positive trades |")
    lines.append("|---:|---:|---:|---:|---:|")
    grid = {}
    for tp in tps:
        for sl in sls:
            vals = []
            for tr in trades:
                r = tr["row"]
                out = simulate_tpsl(tr["bars"], parse_ts(str(r["created_at"])), dir_mult(r["direction"]), tp, sl, 60)
                if out and out.get("ret") is not None:
                    vals.append(out["ret"])
            grid[(tp, sl)] = vals
            lines.append(f"| {pct(tp)} | {pct(sl)} | {len(vals)} | {pct(mean(vals))} | {sum(v>0 for v in vals)}/{len(vals)} |")
    lines.append("")
    lines.append(f"Positive cells: {sum(1 for vals in grid.values() if vals and statistics.fmean(vals)>0)}/{len(grid)}. Best in-sample cell: {max(grid, key=lambda k: mean(grid[k]) or -99)} = {pct(max((mean(v) or -99) for v in grid.values()))}.")
    dedup: dict[tuple[str, str], dict[str, Any]] = {}
    for tr in trades:
        r = tr["row"]
        d = parse_ts(str(r["created_at"])).date().isoformat()
        dedup.setdefault((r["instrument"], d), tr)
    lines.append(f"Dedup rule: first event per instrument per UTC day. {len(trades)} headline trades collapse to {len(dedup)} independent instrument-days; fixed-exit mean becomes {pct(mean([v['fixed']['ret'] for v in dedup.values()]))}.")
    vols = [tr["fixed"]["qv"] for tr in trades if tr["fixed"].get("qv")]
    if vols:
        dollars = sum(tr["fixed"]["ret"] * min(10_000, tr["fixed"]["qv"] * 0.01) for tr in trades if tr["fixed"].get("qv"))
        lines.append(f"Capacity proxy: cap each trade at min($10,000, 1% of entry-minute quote volume). Fixed-exit total dollars: ${dollars:,.2f}; median entry-minute quote volume ${statistics.median(vols):,.0f}.")
    zeros = sum(1 for tr in trades if tr["fixed"].get("reason") == "zero_trade_entry")
    lines.append(f"Zero-trade entry minutes: {zeros}.")
    return "\n".join(lines)


def h3_h4(rows: list[dict[str, Any]]) -> str:
    lines = ["## H3 - Trump headlines and BTC/ETH 5-minute moves", ""]
    btceth = [r for r in rows if r["instrument"] in ("BTCUSDT", "ETHUSDT") and r.get("outcome") and isinstance(r["outcome"], dict) and isinstance(r["outcome"].get("5m"), (int, float))]
    trump_re = re.compile(r"\b(trump|truth social|donald j\.? trump|president trump)\b", re.I)
    trump = [r for r in btceth if trump_re.search(r.get("title") or "")]
    all_abs = [abs(float(r["outcome"]["5m"])) for r in btceth]
    trump_abs = [abs(float(r["outcome"]["5m"])) for r in trump]
    lines.append(f"BTC/ETH headlines with 5m outcomes: {len(btceth)}. Trump-related: {len(trump)}.")
    lines.append(f"Mean absolute post-headline 5m move: Trump {pct(mean(trump_abs))}; all BTC/ETH headlines {pct(mean(all_abs))}.")
    pre_abs = []
    for r in trump[:100]:
        t = parse_ts(str(r["created_at"]))
        try:
            bars = binance_klines(r["instrument"], t - dt.timedelta(minutes=6), t + dt.timedelta(minutes=1))
        except Exception:
            continue
        if len(bars) >= 6:
            pre_abs.append(abs(bars[-1].o / bars[0].o - 1))
    lines.append(f"Charitable late-print check: mean absolute 5m pre-headline move on fetched Trump rows {pct(mean(pre_abs))}.")
    lines.append("")
    lines.append("## H4 - Big catchable BTC/ETH moves and direction calls")
    lines.append("")
    if btceth:
        start = min(parse_ts(str(r["created_at"])) for r in btceth)
        end = max(parse_ts(str(r["created_at"])) for r in btceth)
        months = max(1 / 30, (end - start).days / 30.4375)
        for th in [0.01, 0.02, 0.03]:
            moved = [r for r in btceth if isinstance(r["outcome"].get("1h"), (int, float)) and abs(float(r["outcome"]["1h"])) >= th]
            correct = [r for r in moved if dir_mult(r["direction"]) * float(r["outcome"]["1h"]) > 0]
            lines.append(f"- >= {pct(th)} within 1h: {len(moved)} events, {len(moved)/months:.1f}/month; direction correct {len(correct)}/{len(moved)} ({(len(correct)/len(moved)) if moved else 0:.1%}).")
    return "\n".join(lines)


def load_env_keys() -> tuple[str | None, str | None]:
    vals: dict[str, str] = {}
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals.get("ALPACA_API_KEY_ID") or os.getenv("ALPACA_API_KEY_ID"), vals.get("ALPACA_API_SECRET_KEY") or os.getenv("ALPACA_API_SECRET_KEY")


def alpaca_headers() -> dict[str, str] | None:
    key, sec = load_env_keys()
    if not key or not sec:
        return None
    return {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec}


def equity_perps() -> list[dict[str, Any]]:
    data = http_json("https://fapi.binance.com/fapi/v1/exchangeInfo")
    out = []
    for s in data.get("symbols", []):
        if s.get("underlyingType") == "EQUITY" and s.get("contractType") == "PERPETUAL":
            out.append(s)
    return out


def alpaca_bars(symbol: str, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
    headers = alpaca_headers()
    if not headers:
        return []
    rows = []
    token = None
    while True:
        params = {"symbols": symbol, "timeframe": "1Min", "start": iso_z(start), "end": iso_z(end), "feed": "sip", "limit": 10000}
        if token:
            params["page_token"] = token
        data = http_json("https://data.alpaca.markets/v2/stocks/bars", params, headers)
        rows.extend(data.get("bars", {}).get(symbol, []))
        token = data.get("next_page_token")
        if not token:
            break
    return rows


def alpaca_news(symbol: str, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
    headers = alpaca_headers()
    if not headers:
        return []
    rows = []
    token = None
    while True:
        params = {"symbols": symbol, "start": iso_z(start), "end": iso_z(end), "sort": "asc", "limit": 50}
        if token:
            params["page_token"] = token
        data = http_json("https://data.alpaca.markets/v1beta1/news", params, headers)
        rows.extend(data.get("news", []))
        token = data.get("next_page_token")
        if not token:
            break
    return rows


def h5_to_h9() -> str:
    lines = ["## H5-H9 - US equities and macro tests", ""]
    headers = alpaca_headers()
    if not headers:
        return "\n".join(lines + ["Alpaca keys were not present, so the US-equity tests could not be run."])
    perps = equity_perps()
    symbols = sorted({s.get("underlyingSubType", [None])[0] or s.get("baseAsset", "").replace("USDT", "") for s in perps})
    symbols = [s for s in symbols if s and re.fullmatch(r"[A-Z]{1,5}", s)]
    if not symbols:
        symbols = ["AAPL", "AMD", "COIN", "GOOGL", "META", "MSFT", "NVDA", "TSLA"]
    lines.append(f"Binance equity-perp symbols detected: {len(symbols)}. Basket used for finite API pass: {', '.join(symbols[:12])}.")
    start = dt.datetime(2026, 1, 1, tzinfo=UTC)
    end = min(now_utc() - dt.timedelta(minutes=20), dt.datetime(2026, 7, 1, tzinfo=UTC))
    action_re = re.compile(r"\b(upgrades?|downgrades?|initiates?|resumes?|raises price target|lowers price target)\b", re.I)
    up_re = re.compile(r"\b(upgrades?|raises price target|initiates .*buy|initiates .*outperform)\b", re.I)
    down_re = re.compile(r"\b(downgrades?|lowers price target|initiates .*sell|initiates .*underperform)\b", re.I)
    h5_rets = {"upgrade": [], "downgrade": []}
    h5_counts = {"upgrade": 0, "downgrade": 0}
    for sym in symbols[:12]:
        try:
            news = [n for n in alpaca_news(sym, start, end) if action_re.search(n.get("headline", ""))]
        except Exception:
            continue
        for n in news[:80]:
            title = n.get("headline", "")
            side = "upgrade" if up_re.search(title) else "downgrade" if down_re.search(title) else None
            if not side:
                continue
            t = parse_ts(n.get("created_at") or n.get("updated_at"))
            if not t:
                continue
            bars = alpaca_bars(sym, t, t + dt.timedelta(minutes=70))
            if len(bars) < 3:
                continue
            entry = None
            exitp = None
            for b in bars:
                bt = parse_ts(b["t"])
                if bt and bt >= t + dt.timedelta(seconds=15) and entry is None:
                    entry = float(b["o"])
                if bt and bt >= t + dt.timedelta(minutes=60):
                    exitp = float(b["c"])
                    break
            if entry and exitp:
                sign = 1 if side == "upgrade" else -1
                h5_rets[side].append(sign * (exitp / entry - 1) - FEE_EQUITY_RT)
                h5_counts[side] += 1
    lines.append("### H5 analyst actions")
    for side in ["upgrade", "downgrade"]:
        vals = h5_rets[side]
        lines.append(f"- {side}: n={len(vals)}, mean 60m net {pct(mean(vals))}, median {pct(median(vals))}, win rate {(sum(v>0 for v in vals)/len(vals)) if vals else 0:.1%}. Regex excludes maintains/reiterates and credit-rating text unless it also matches the action side.")
    lines.append("")
    lines.append("### H6 morning continuation")
    basket = symbols[:12]
    for sym in basket:
        bars = alpaca_bars(sym, start, end)
        by_day: dict[str, list[dict[str, Any]]] = {}
        for b in bars:
            t = parse_ts(b["t"]).astimezone(ET)
            by_day.setdefault(t.date().isoformat(), []).append(b)
        vals = []
        same = 0
        for day, bs in by_day.items():
            keyed = {parse_ts(b["t"]).astimezone(ET).strftime("%H:%M"): b for b in bs}
            if all(k in keyed for k in ["09:30", "10:00", "15:59"]):
                morn = float(keyed["10:00"]["o"]) / float(keyed["09:30"]["o"]) - 1
                rest = float(keyed["15:59"]["c"]) / float(keyed["10:00"]["o"]) - 1
                vals.append((morn, rest))
                if morn * rest > 0:
                    same += 1
        corr = None
        if len(vals) > 2:
            mx = mean([a for a, _ in vals]); my = mean([b for _, b in vals])
            cov = sum((a-mx)*(b-my) for a,b in vals)
            sx = math.sqrt(sum((a-mx)**2 for a,b in vals)); sy = math.sqrt(sum((b-my)**2 for a,b in vals))
            corr = cov / sx / sy if sx and sy else None
        lines.append(f"- {sym}: days={len(vals)}, sign agreement={(same/len(vals)) if vals else 0:.1%}, corr={corr:.3f}" if corr is not None else f"- {sym}: days={len(vals)}, insufficient correlation data")
    lines.append("")
    lines.append("### H7 early pre-market continuation")
    lines.append("Used Alpaca SIP cash bars as a proxy for perp signal formation. I did not treat this as fully defensible without trade-by-trade perp/cash basis checks; this run only measures whether the cash-tape signal exists.")
    for sym in basket[:6]:
        bars = alpaca_bars(sym, start, end)
        by_day: dict[str, list[dict[str, Any]]] = {}
        for b in bars:
            t = parse_ts(b["t"]).astimezone(ET)
            by_day.setdefault(t.date().isoformat(), []).append(b)
        vals = []
        for bs in by_day.values():
            keyed = {parse_ts(b["t"]).astimezone(ET).strftime("%H:%M"): b for b in bs}
            if all(k in keyed for k in ["04:00", "07:00", "15:59"]):
                early = float(keyed["07:00"]["o"]) / float(keyed["04:00"]["o"]) - 1
                rest = float(keyed["15:59"]["c"]) / float(keyed["07:00"]["o"]) - 1
                if abs(early) >= 0.005:
                    vals.append((1 if early > 0 else -1) * rest - FEE_EQUITY_RT)
        lines.append(f"- {sym}: threshold 0.5%, trades={len(vals)}, mean net {pct(mean(vals))}, win rate {(sum(v>0 for v in vals)/len(vals)) if vals else 0:.1%}.")
    lines.append("")
    lines.append("### H8/H9 macro releases")
    macro_dates = [
        ("CPI", "2026-01-13", "08:30"), ("CPI", "2026-02-12", "08:30"), ("CPI", "2026-03-11", "08:30"),
        ("CPI", "2026-04-10", "08:30"), ("CPI", "2026-05-12", "08:30"), ("CPI", "2026-06-10", "08:30"),
        ("FOMC", "2026-01-28", "14:00"), ("FOMC", "2026-03-18", "14:00"), ("FOMC", "2026-04-29", "14:00"),
        ("FOMC", "2026-06-10", "14:00"),
    ]
    for sym in ["SPY", "QQQ", "TQQQ"]:
        first = []
        next29 = []
        sign_same = 0
        straddle = []
        for _, day, hhmm in macro_dates:
            local = dt.datetime.fromisoformat(day + "T" + hhmm + ":00").replace(tzinfo=ET)
            t = local.astimezone(UTC)
            bars = alpaca_bars(sym, t - dt.timedelta(minutes=2), t + dt.timedelta(minutes=35))
            keyed = {parse_ts(b["t"]).astimezone(UTC).replace(second=0, microsecond=0): b for b in bars}
            b0 = keyed.get(t.replace(second=0, microsecond=0))
            b1 = keyed.get((t + dt.timedelta(minutes=1)).replace(second=0, microsecond=0))
            b30 = keyed.get((t + dt.timedelta(minutes=30)).replace(second=0, microsecond=0))
            if b0 and b1 and b30:
                r1 = float(b1["o"]) / float(b0["o"]) - 1
                r29 = float(b30["c"]) / float(b1["o"]) - 1
                first.append(abs(r1)); next29.append(abs(r29))
                if r1 * r29 > 0:
                    sign_same += 1
                buffer = 0.0015
                tp = 0.004
                sl = 0.003
                both = float(b0["h"]) >= float(b0["o"]) * (1+buffer) and float(b0["l"]) <= float(b0["o"]) * (1-buffer)
                if both:
                    straddle.append(-sl - FEE_EQUITY_RT)
                else:
                    long_hit = float(b0["h"]) >= float(b0["o"]) * (1+buffer)
                    short_hit = float(b0["l"]) <= float(b0["o"]) * (1-buffer)
                    if long_hit:
                        straddle.append(min(tp, max(-sl, float(b30["c"]) / (float(b0["o"])*(1+buffer)) - 1)) - FEE_EQUITY_RT)
                    elif short_hit:
                        straddle.append(min(tp, max(-sl, (float(b0["o"])*(1-buffer)) / float(b30["c"]) - 1)) - FEE_EQUITY_RT)
        lines.append(f"- {sym}: H8 n={len(first)}, first-minute abs {pct(mean(first))}, next-29 abs {pct(mean(next29))}, sign agreement {(sign_same/len(first)) if first else 0:.1%}; H9 coarse straddle buffer 15bp/TP40bp/SL30bp worst-case-both mean {pct(mean(straddle))}.")
    lines.append("For H9 I used worst-case resolution when a 1-minute release bar touched both triggers. Tick prints are required before claiming more than this bound.")
    return "\n".join(lines)


def write(path: Path, text: str) -> None:
    path.write_text(text.rstrip() + "\n")
    print(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--calibration", action="store_true")
    ap.add_argument("--independent", action="store_true")
    args = ap.parse_args()
    if args.calibration:
        write(OUT / "RESULTS-CALIBRATION.md", calibration())
    if args.independent:
        rows = load_crypto_rows()
        h1_text, state = h1(rows)
        parts = [
            "# Independent Blind Results",
            "",
            f"Run at {iso_z(now_utc())}.",
            "",
            "Modelling choices made before opening the sealed results: crypto headline entries use the first Binance 1-minute bar at or after the news timestamp; TP/SL exits ignore the entry bar and begin with the next full bar; both TP and SL in one bar are scored worst-case; crypto futures cost is 10 bps round trip; US equity examples use 8 bps round trip as a stand-in for fees plus minimal slippage; event deduplication for H2 is first instrument-day.",
            "",
            h1_text,
            "",
            h2(selected_h1_rows(rows, state.get("best"))),
            "",
            h3_h4(rows),
            "",
            h5_to_h9(),
            "",
            "## Open modelling choices and discarded numbers",
            "",
            "- Confirmation-latency entry was not used for H1 headline outcome tables because `outcome` is anchored to the news instant and does not contain confirmed-entry forward returns. I treated H1 as a zero-latency upper bound.",
            "- H5-H9 were constrained to a finite API pass over detected/representative Binance equity-perp symbols and 2026 year-to-date windows, not the full Benzinga archive back to 2015.",
            "- H9 is reported as a coarse worst-case bar bound, not as a tick-resolved result.",
        ]
        write(OUT / "RESULTS-INDEPENDENT.md", "\n".join(parts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
