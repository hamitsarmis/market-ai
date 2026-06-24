# intelligence

Pure Python library for Market AI: **news interpretation**, **pgvector analog
enrichment**, and the **backtest harness**. No web framework, no WebSocket — the DB
connection is owned by backend-core and passed in. Shapes come from
`contract/CONTRACT.md`; the confirmation parameters come from
`policy/confirmation-policy.yaml`.

> Build-order note: this library is built **first** to *measure edge* before the
> rest of the stack exists (README → "Build order"). The backtest is the priority.

## Layout

```
src/intelligence/
  contracts.py     Pydantic models mirroring CONTRACT.md (§1–§10)
  config.py        load_policy() + default model strings
  embeddings.py    Embedder interface; StubEmbedder (default), BGE, Voyage
  interpreter.py   interpret(news) -> InterpretedSignal  (Anthropic forced tool use)
  prices.py        PriceSeries / PriceStore (kline-backed queries)
  returns.py       forward_returns() + direction adjustment
  confirmation.py  simulate_confirmation() — the policy's confirmation criteria
  metrics.py       aggregate per-signal returns -> Metrics (CONTRACT §9)
  enrichment.py    enrich() pgvector analog + seed_store()
  synthetic.py     planted-edge dataset for the offline smoke test
  backtest.py      run_backtest() + CLI (python -m intelligence.backtest)
```

## Develop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Fetch real data (datafeeds)

Batch/historical fetchers that emit the CSV schemas below — distinct from
backend-core's live websocket adapters.

```bash
# aligned pair: news + the klines that cover it (padded for the 4h horizon)
python -m intelligence.datafeeds dataset --symbols BTCUSDT,ETHUSDT --pages 5 --out-dir ./data

# or each feed on its own
python -m intelligence.datafeeds klines --symbols BTCUSDT,ETHUSDT --interval 1m \
    --start 2026-06-01 --end 2026-06-08 --out klines.csv
python -m intelligence.datafeeds news --pages 5 --out news.csv
```

- **Binance** klines via `GET /api/v3/klines` (free, no auth; pass
  `--base-url https://api.binance.us` to switch region).
- **Tree of Alpha** news via `GET /api/history` (public). One page ≈ 1000 items ≈
  ~2 days; `--pages` walks further back via the `before` cursor. Symbol hints are
  derived from each item's `suggestions`.

> With klines for only BTCUSDT/ETHUSDT, news the interpreter maps to other symbols
> shows up as `skipped(no price)` — fetch more symbols, or rely on macro news being
> mapped to BTC/ETH.

## Run the backtest

Offline demo (no API key, no data — synthetic planted edge, validates the pipeline):

```bash
python -m intelligence.backtest --synthetic --n-events 40
```

Real data:

```bash
python -m intelligence.backtest --news news.csv --price klines.csv --primary-horizon 1h
# add --json for machine-readable output
```

It reports two strategies side by side — **raw bias** (enter at the news time) vs
**confirmed** (enter only when the confirmation criteria fire) — overall and per
`event_type`, with `mean_return`, `hit_rate`, and the confidence↔return correlation.

### Expected CSV schemas

- **price** (`--price`): one row per kline, columns
  `instrument, open_time, open, high, low, close, volume`. `open_time` is epoch-ms
  or an ISO timestamp.
- **news** (`--news`): flexible columns — `id, source,
  received_at|timestamp|time, published_at, title, body, symbols, url`. The
  interpreter assigns the instrument; `symbols` is just a hint.

The real-data path calls the Anthropic API (set `ANTHROPIC_API_KEY`); the model
defaults to `DEFAULT_BACKTEST_MODEL` and is overridable with `--model` / env.

## Embeddings

`get_embedder("stub"|"bge"|"voyage")`. Default is the deterministic, dependency-free
**stub** (offline, reproducible). For real retrieval install an extra:
`pip install -e ".[bge]"` (local bge-m3) or `.[voyage]` (hosted; needs
`VOYAGE_API_KEY`).

## Containerization

This library produces **no image of its own**. It is installed into the
`backend-core` image as a path dependency, and the backtest runs there:

```bash
docker compose run --rm backend python -m intelligence.backtest --synthetic
```

## Reconciliation note (contract types)

CONTRACT §11 names backend-core as the single source of the Pydantic shapes.
backend-core does not exist yet, so `contracts.py` holds them now, mirroring
`CONTRACT.md` exactly. When backend-core is built these must be promoted to a
shared contract-types package both import — not duplicated by hand.
