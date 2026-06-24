"""CLI: fetch historical data for the backtest.

  python -m intelligence.datafeeds klines  --symbols BTCUSDT,ETHUSDT --interval 1m \
      --start 2026-06-01 --end 2026-06-08 --out klines.csv
  python -m intelligence.datafeeds news    --pages 5 --out news.csv
  python -m intelligence.datafeeds dataset --symbols BTCUSDT,ETHUSDT --pages 5 \
      --out-dir ./data        # aligned news.csv + klines.csv ready for the backtest
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone

import pandas as pd

from .binance import DEFAULT_BASE_URL as BINANCE_BASE
from .binance import INTERVAL_MS, fetch_klines_csv, to_ms
from .treenews import DEFAULT_BASE_URL as TREENEWS_BASE
from .treenews import fetch_news, news_to_frame

# Pad klines so confirmation has pre-news reference and 4h forward returns exist.
_PRE_PAD_MS = 600_000  # 10 min before first news
_POST_PAD_MS = 14_400_000 + 600_000  # 4h + 10 min after last news


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _csv_symbols(value: str) -> list[str]:
    return [s.strip().upper() for s in value.split(",") if s.strip()]


def _cmd_klines(args) -> int:
    end = args.end or _now_ms()
    frame = fetch_klines_csv(
        _csv_symbols(args.symbols), args.interval, args.start, end, args.out, base_url=args.base_url
    )
    print(f"wrote {len(frame)} klines rows -> {args.out}")
    return 0


def _cmd_news(args) -> int:
    frame = news_to_frame(
        fetch_news(
            pages=args.pages,
            before=to_ms(args.before) if args.before else None,
            until_ms=to_ms(args.until) if args.until else None,
            base_url=args.base_url,
        )
    )
    frame.to_csv(args.out, index=False)
    print(f"wrote {len(frame)} news rows -> {args.out}")
    return 0


def _cmd_dataset(args) -> int:
    items = fetch_news(
        pages=args.pages,
        before=to_ms(args.before) if args.before else None,
        until_ms=to_ms(args.until) if args.until else None,
        base_url=args.news_base_url,
    )
    news = news_to_frame(items)
    if news.empty:
        print("no news fetched; aborting", file=sys.stderr)
        return 1

    times = [int(it["time"]) for it in items if it.get("time")]
    start_ms, end_ms = min(times) - _PRE_PAD_MS, max(times) + _POST_PAD_MS
    end_ms = min(end_ms, _now_ms())

    os.makedirs(args.out_dir, exist_ok=True)
    news_path = os.path.join(args.out_dir, "news.csv")
    klines_path = os.path.join(args.out_dir, "klines.csv")
    news.to_csv(news_path, index=False)

    klines = fetch_klines_csv(
        _csv_symbols(args.symbols), args.interval, start_ms, end_ms, klines_path,
        base_url=args.price_base_url,
    )
    span_h = (max(times) - min(times)) / 3_600_000
    print(
        f"dataset ready in {args.out_dir}/\n"
        f"  news.csv   : {len(news)} items over {span_h:.1f}h\n"
        f"  klines.csv : {len(klines)} rows for {args.symbols} @ {args.interval}\n"
        f"next: python -m intelligence.backtest --news {news_path} --price {klines_path}"
    )
    return 0


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m intelligence.datafeeds")
    sub = p.add_subparsers(dest="cmd", required=True)

    k = sub.add_parser("klines", help="fetch Binance klines -> price CSV")
    k.add_argument("--symbols", required=True, help="comma-separated, e.g. BTCUSDT,ETHUSDT")
    k.add_argument("--interval", default="1m", choices=sorted(INTERVAL_MS))
    k.add_argument("--start", required=True, help="date/datetime or epoch")
    k.add_argument("--end", help="date/datetime or epoch (default: now)")
    k.add_argument("--out", default="klines.csv")
    k.add_argument("--base-url", default=BINANCE_BASE, help="e.g. https://api.binance.us")
    k.set_defaults(func=_cmd_klines)

    n = sub.add_parser("news", help="fetch Tree News history -> news CSV")
    n.add_argument("--pages", type=int, default=5, help="history pages (<=1000 items each)")
    n.add_argument("--before", help="only items before this date/epoch")
    n.add_argument("--until", help="stop once older than this date/epoch")
    n.add_argument("--out", default="news.csv")
    n.add_argument("--base-url", default=TREENEWS_BASE)
    n.set_defaults(func=_cmd_news)

    d = sub.add_parser("dataset", help="aligned news.csv + klines.csv for the backtest")
    d.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    d.add_argument("--interval", default="1m", choices=sorted(INTERVAL_MS))
    d.add_argument("--pages", type=int, default=5)
    d.add_argument("--before")
    d.add_argument("--until")
    d.add_argument("--out-dir", default="./data")
    d.add_argument("--news-base-url", default=TREENEWS_BASE)
    d.add_argument("--price-base-url", default=BINANCE_BASE)
    d.set_defaults(func=_cmd_dataset)
    return p


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
