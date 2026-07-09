# Data sources — everything is free, nothing needs a paid tier

## Postgres (crypto side)

```bash
docker compose up -d postgres
docker compose exec postgres psql -U market -d market
```

`signals`: one row per interpreted headline.

| column | meaning |
|---|---|
| `news_event_id` | joins to `news_events` |
| `instrument` | e.g. BTCUSDT — chosen by the interpreter, not by the source |
| `direction` | bullish / bearish / neutral |
| `confidence` | 0..1, from the LLM |
| `event_type` | macro_regime / exploit / depeg / regulation / listing / other |
| `state` | NEW → ANALYZED → PENDING_CONFIRMATION → TRADE_SIGNAL \| EXPIRED |
| `created_at` | **the news instant.** Everything in `outcome` is anchored here. |
| `confirmation` | `price_at_signal` (price at `created_at`), `price_at_confirm`, `confirmed_at` |
| `outcome` | jsonb: `{"5m":…, "15m":…, "1h":…, "4h":…}` raw forward returns from `created_at`. May also carry a `"strategy"` key written by the live exit engine, and `{"error":"no_price_data"}` for delisted symbols. |

`news_events`: `id`, `title`, `url`, `received_at`, `published_at`, `raw`.

Returns in `outcome` are **raw** — not adjusted for direction. Multiply by −1 for bearish.

~4.6k events, 2026-06-25 → present. Roughly 4.5k terminal signals, ~70 of them
TRADE_SIGNAL.

## Alpaca (US equities) — free tier

Keys are in `.env` as `ALPACA_API_KEY_ID` / `ALPACA_API_SECRET_KEY`. Never print them.

| endpoint | what | limits |
|---|---|---|
| `GET data.alpaca.markets/v1beta1/news` | Benzinga archive back to 2015. `symbols=` filter, `start`/`end`, `sort=asc`, `limit=50` (hard cap), `page_token` | ~130 articles/day overall |
| `GET .../v2/stocks/bars` | 1-minute SIP bars, **including pre/post market**. `feed=sip`, `timeframe=1Min`, `limit=10000`, `page_token` | free requires `end` ≥15 min in the past |
| `GET .../v2/stocks/trades` | nanosecond trade prints. Same auth, same 15-minute rule | pages of 10000 |

Rate limit is 200 requests/minute on the free plan. A long archive walk will trip it; back
off rather than dying, and remember the `symbols=` filter cuts the volume by ~20x.

Bars carry `o h l c v` plus `n` (trade count) and `vw`. **`v` is share volume; index 7 in
the raw Binance kline is quote volume — do not confuse the two when sizing positions.**

## Binance — public, no key

| endpoint | what |
|---|---|
| `api.binance.com/api/v3/klines` | spot klines. Row: `[open_time, o, h, l, c, volume, close_time, quote_volume, trades, …]` |
| `fapi.binance.com/fapi/v1/klines` | USDⓈ-M perpetual klines |
| `fapi.binance.com/fapi/v1/exchangeInfo` | every perp. Filter `underlyingType == "EQUITY"` for the stock perps; `onboardDate` is when each was listed |

Equity perps were listed recently. Check `onboardDate` before assuming a perp price path
exists for a historical event — most of them do not go back more than a few months.

## Costs to assume

- **Crypto futures taker:** 0.05% per side → 0.10% round trip. (Spot is 0.10% per side; using
  spot fees on a futures strategy doubles the cost and is wrong.)
- **Slippage:** not included in any exchange fee. On a thin book in a news minute it can
  exceed the stop distance. Model it; do not assume fills at the touch.

## The interpreter (only if you need to re-label)

`claude -p` through the Claude Code subscription, not the paid API. `interpreter_cli.py`
strips `ANTHROPIC_API_KEY` from the subprocess env — if that variable is set, the CLI bills
the API instead and silently defeats the point. Each call costs ~13k tokens, so gate it: a
regex prefilter first, then the LLM only on candidates. Parallelise with a thread pool;
wall-clock, not quota, is the binding constraint.
