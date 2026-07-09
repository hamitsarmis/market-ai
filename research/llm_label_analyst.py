"""Does the analyst-downgrade edge survive an LLM-cleaned sample, or was it regex noise?

`binance_equity_edge.py` found: downgrade + intraday, 15/16 TP/SL grid cells positive,
monotone in both axes (n=58, 2yr). But the sample came from a regex that both
over-collects ("credit downgrade", "downgraded guidance") and under-collects
("turns bearish on", "sours on", "cuts rating"). If the edge is real it should
STRENGTHEN on a cleaned sample; if it was a regex artifact it should evaporate.

Three stages, each cached to disk so a re-run is free:
  1. news    — 2yr Benzinga archive for Binance's equity-perp tickers (~90k headlines,
               15 min, cached to news_cache.json)
  2. label   — a LOOSE regex narrows to analyst-ish headlines, then `claude -p`
               (Haiku, Claude Code subscription — no API billing) labels each as a
               directional analyst call or not. Cached by news id, so quota is paid once.
  3. measure — same exit engine + reporting discipline as before (unfitted baseline,
               full grid, positive-cell count, intraday/overnight apart).

Quota note: each `claude -p` costs ~13k tokens (Claude Code system context). --max-calls
bounds it. See memory 'interpretation-via-claude-code-not-api'.

    python research/llm_label_analyst.py --stage news       # cache the archive
    python research/llm_label_analyst.py --stage label --max-calls 250
    python research/llm_label_analyst.py --stage measure
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "intelligence", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from intelligence.tp_sl import Bar, simulate_tp_sl  # noqa: E402
from binance_equity_edge import (  # noqa: E402
    SL_GRID, TP_GRID, binance_equity_tickers, fetch_news_for, fmt, stats,
)
from stocks_feasibility import ENTRY_LAG_S, MAX_HOLD_MIN, _headers, _keys, fetch_bars, is_regular_session  # noqa: E402

HERE = os.path.dirname(__file__)
NEWS_CACHE = os.path.join(HERE, ".cache_news_2yr.json")
LABEL_CACHE = os.path.join(HERE, ".cache_labels.json")

# Bearish analyst actions only. The `upgrade` side was dead in three independent runs
# (2yr n=152 intraday PF 0.43; overnight 0/16 cells) — noise cannot manufacture a signal,
# so a dirty sample showing "dead" stays dead when cleaned. Spending quota there is waste.
#
# Recall-first WITHIN the bearish class: deliberately includes the paraphrases the strict
# regex missed ("turns bearish", "sours on", "cuts rating"). The LLM supplies precision
# (it correctly rejects "Moody's downgrades CREDIT rating", verified).
#
# Sizing: a genuinely loose gate (bare buy/sell/cuts/raises) matched ~13k headlines over
# 2yr = ~35h of `claude -p`. This gate matches ~292. Measured, not guessed.
BEARISH = re.compile(
    r"\b(downgrade[sd]?|underweight|underperform|sell rating|"
    r"turns? (bearish|negative)|(bearish|negative) on|sours? on|"
    r"cuts? \w*\s*rating|lowers? \w*\s*rating)\b",
    re.I,
)

SYSTEM = (
    "You classify a single US-stock news headline. Decide whether it is a DIRECTIONAL "
    "sell-side analyst action on the named company — i.e. an analyst/bank changing its "
    "rating or stance in a way that implies buying or selling the stock.\n"
    "- analyst_downgrade: rating cut toward sell/underweight/underperform, or an analyst "
    "turning bearish/negative on the name.\n"
    "- analyst_upgrade: rating raised toward buy/overweight/outperform, or an analyst "
    "turning bullish/positive.\n"
    "- other: everything else. This INCLUDES: moves to neutral/hold/equal-weight (not "
    "directional), price-target-only changes with no rating change, credit-rating or "
    "guidance downgrades (not sell-side stock ratings), earnings, product news, "
    "multi-company roundups, and macro pieces.\n"
    "Crucially, a rating must CHANGE. 'Maintains Underweight', 'Reiterates Sell', "
    "'Keeps Buy' are NOT actions — they restate an existing stance and carry no new "
    "information. Label those other, even when the stance itself is bearish.\n"
    "Be strict: when in doubt, answer other."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["analyst_downgrade", "analyst_upgrade", "other"]},
        "confidence": {"type": "number"},
    },
    "required": ["kind", "confidence"],
    "additionalProperties": False,
}


def label_one(headline: str, *, model: str = "haiku", timeout_s: float = 90.0) -> dict | None:
    """One `claude -p` call. Strips ANTHROPIC_API_KEY so it bills the Claude Code
    subscription, not the API (see memory 'interpretation-via-claude-code-not-api')."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = ["claude", "-p", headline, "--system-prompt", SYSTEM,
           "--exclude-dynamic-system-prompt-sections",
           "--json-schema", json.dumps(SCHEMA), "--model", model, "--output-format", "json"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s,
                           stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        return None
    if p.returncode != 0:
        return None
    try:
        env_json = json.loads(p.stdout)
    except json.JSONDecodeError:
        return None
    out = env_json.get("structured_output")
    return out if isinstance(out, dict) else None


def stage_news() -> None:
    with httpx.Client() as bc:
        tickers = binance_equity_tickers(bc)
    kid, ksec = _keys()
    end = datetime.now(timezone.utc) - timedelta(minutes=20)
    start = end - timedelta(days=730)
    with httpx.Client(headers=_headers(kid, ksec)) as c:
        news = fetch_news_for(c, tickers, start, end)
    slim = [{"id": n["id"], "headline": n["headline"], "created_at": n["created_at"],
             "symbols": [s for s in (n.get("symbols") or []) if s in tickers],
             "n_symbols": len(n.get("symbols") or [])} for n in news]
    json.dump(slim, open(NEWS_CACHE, "w"))
    loose = [n for n in slim if n["symbols"] and n["n_symbols"] <= 3 and BEARISH.search(n["headline"])]
    print(f"cached {len(slim)} headlines -> {NEWS_CACHE}")
    print(f"loose analyst-ish candidates: {len(loose)}")


def stage_label(max_calls: int, model: str, workers: int) -> None:
    """Label the bearish pool with `claude -p`, in parallel.

    Each call is an independent subprocess (~9.4s, ~13k tokens), so wall-clock is the
    binding cost, not quota-per-second — a thread pool cuts 46min to ~8min without
    changing what we spend. Results are cached by news id after every completion, so
    an interrupted run resumes for free.
    """
    news = json.load(open(NEWS_CACHE))
    labels = json.load(open(LABEL_CACHE)) if os.path.exists(LABEL_CACHE) else {}
    todo = [n for n in news
            if n["symbols"] and n["n_symbols"] <= 3 and BEARISH.search(n["headline"])
            and str(n["id"]) not in labels][:max_calls]
    print(f"bearish pool: {len(todo)} to label ({len(labels)} cached), {workers} workers")
    t0 = time.time()
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(label_one, n["headline"], model=model): n for n in todo}
        for fut in as_completed(futs):
            n = futs[fut]
            try:
                r = fut.result()
            except Exception:
                r = None
            labels[str(n["id"])] = r or {"kind": "error", "confidence": 0.0}
            done += 1
            if done % 20 == 0 or done == len(todo):
                json.dump(labels, open(LABEL_CACHE, "w"))
                el = time.time() - t0
                print(f"  {done}/{len(todo)}  {el/done:.2f}s/call(eff)  "
                      f"eta {(len(todo)-done)*el/done/60:.1f}m", file=sys.stderr)
    json.dump(labels, open(LABEL_CACHE, "w"))
    kinds = defaultdict(int)
    for v in labels.values():
        kinds[v["kind"]] += 1
    print(f"labels: {dict(kinds)}  ({(time.time()-t0)/60:.1f} min)")


def stage_measure(fee: float, min_conf: float) -> None:
    news = {str(n["id"]): n for n in json.load(open(NEWS_CACHE))}
    labels = json.load(open(LABEL_CACHE))
    kid, ksec = _keys()

    groups = defaultdict(list)
    for nid, lab in labels.items():
        if lab["kind"] not in ("analyst_downgrade", "analyst_upgrade"):
            continue
        if lab.get("confidence", 0) < min_conf:
            continue
        n = news.get(nid)
        if not n:
            continue
        groups[lab["kind"]].append({
            "t0": datetime.fromisoformat(n["created_at"].replace("Z", "+00:00")),
            "symbol": n["symbols"][0],
            "direction": "bearish" if lab["kind"] == "analyst_downgrade" else "bullish",
        })
    for k, v in sorted(groups.items()):
        print(f"{k}: {len(v)} LLM-confirmed events (conf>={min_conf})")

    with httpx.Client(headers=_headers(kid, ksec)) as c:
        for name, items in sorted(groups.items()):
            buckets = {"intraday": defaultdict(list), "overnight": defaultdict(list)}
            skipped = 0
            for it in items:
                et = it["t0"] + timedelta(seconds=ENTRY_LAG_S)
                raw = fetch_bars(c, it["symbol"], et, MAX_HOLD_MIN)
                after = [b for b in raw
                         if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) >= et]
                if len(after) < 6 or after[0]["o"] <= 0:
                    skipped += 1
                    continue
                entry = after[0]["o"]
                bars = [Bar(b["h"], b["l"], b["c"]) for b in after]
                sess = "intraday" if is_regular_session(it["t0"]) else "overnight"
                sign = 1.0 if it["direction"] == "bullish" else -1.0
                c5 = after[min(4, len(after) - 1)]["c"]
                buckets[sess]["baseline"].append(sign * (c5 - entry) / entry)
                for tp in TP_GRID:
                    for sl in SL_GRID:
                        r = simulate_tp_sl(bars, entry, it["direction"], tp=tp, sl=sl,
                                           max_hold_bars=MAX_HOLD_MIN)
                        buckets[sess][f"tp{tp*100:g}/sl{sl*100:g}"].append(r.ret)

            print(f"\n=== {name} (LLM-labelled) — {len(items)} events, {skipped} no-bars ===")
            for sess in ("intraday", "overnight"):
                b = buckets[sess]
                if not b.get("baseline"):
                    continue
                print(f"  -- {sess}")
                print(f"     BASELINE 5m  {fmt(stats(b['baseline'], fee))}")
                cells = {k: stats(v, fee) for k, v in b.items() if k.startswith("tp")}
                print("     TP/SL grid — net (PF):")
                for tp in TP_GRID:
                    row = []
                    for sl in SL_GRID:
                        s = cells[f"tp{tp*100:g}/sl{sl*100:g}"]
                        pf = "inf" if s["pf"] is None else f"{s['pf']:.2f}"
                        row.append(f"{100*s['net']:+7.2f}% ({pf})".rjust(16))
                    print(f"       TP {tp*100:>4.1f}% " + " ".join(row))
                print("               " + " ".join(f"SL {sl*100:g}%".rjust(16) for sl in SL_GRID))
                vals = list(cells.values())
                pos = sum(1 for s in vals if s["net"] > 0)
                med = sorted(s["net"] for s in vals)[len(vals) // 2]
                print(f"       ↳ {pos}/{len(vals)} cells net-positive, median {100*med:+.2f}%")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["news", "label", "measure"], required=True)
    ap.add_argument("--max-calls", type=int, default=400)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--slippage-bps", type=float, default=5.0)
    ap.add_argument("--min-conf", type=float, default=0.0)
    a = ap.parse_args()
    if a.stage == "news":
        stage_news()
    elif a.stage == "label":
        stage_label(a.max_calls, a.model, a.workers)
    else:
        stage_measure(a.slippage_bps / 10_000.0, a.min_conf)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
