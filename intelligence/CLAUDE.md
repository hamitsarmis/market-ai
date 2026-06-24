# Shared context (read first, treat as READ-ONLY)

@../README.md
@../contract/CONTRACT.md
@../policy/confirmation-policy.md

> All deliverables must be containerized — see the "Containerization (REQUIRED)"
> section in the root `CLAUDE.md`. This agent owns its own `Dockerfile`.

---

# Agent: intelligence

## Role
A pure Python library. **No web framework, no WebSocket.** The DB connection is
managed by backend-core; this library provides pgvector query functions but takes
the connection as a parameter. Three responsibilities: interpretation,
enrichment, backtest.

## Boundaries
- Use the types from `contract/CONTRACT.md`; don't invent new shapes.
- Don't import FastAPI / uvicorn / WS.
- Your output is a clean, testable function/class API; backend-core calls it.

## Modules

### 1. `interpreter`
```
interpret(news: NewsEvent, *, model: str) -> InterpretedSignal
```
- Anthropic SDK, **structured output** (tool use or JSON schema). The schema
  matches CONTRACT §2 exactly and is FLAT.
- Make it configurable to use a fast model (e.g. Haiku) for the live path and a
  stronger model (e.g. Sonnet) for offline backtest labeling. Don't hardcode
  model strings; read them from parameter/config. (Check the Anthropic docs for
  current strings.)
- System prompt: turn a crypto headline into impact + direction + event_type.
  Even if `event_type="listing"`, still label it — the policy does the filtering.
- Log model-call latency (it is the dominant component of time-to-signal).

### 2. `enrichment` (pgvector analog)
```
enrich(signal: Signal, conn) -> AnalogStats
```
- Embed the news summary + `event_type` + `instrument` (Voyage or local
  `bge-m3`; configurable).
- Metadata filter first (same instrument + event_type), then cosine:
  `ORDER BY embedding <=> :vec LIMIT k`.
- Aggregate the forward returns of the k analogs → `mean_return` / `hit_rate` /
  `dispersion` (CONTRACT §3).
- If the corpus is small, `sample_size` comes back low — don't hide it, always
  return it.

### 3. `backtest`  ← **PRIORITY**
```
run_backtest(news_csv, price_csv, params) -> BacktestReport
seed_store(news_csv, price_csv, conn) -> None
```
- Take `news_csv` (historical news) + `price_csv` (historical Binance klines).
- Run each news item through the `interpreter` (offline), compute forward returns
  from price (5m / 15m / 1h / 4h).
- Also **simulate** the confirmation policy (taking parameters from policy):
  compare the return of confirmed signals vs. raw bias.
- Output: `Metrics` per `event_type` and overall (CONTRACT §9). In particular:
  confidence ↔ return correlation, hit_rate, mean return.
- **`seed_store`:** writes the same processed event+return records into the
  `event_embeddings` table. Backtest and live analog use the SAME data — one
  pipeline.
- This module answers "is there an edge?". **Finish this first, look at the
  results, then do the rest.** If the result is negative, stop and revisit the
  assumptions.

## Tests
- `interpreter`: golden tests with fixed news examples.
- `backtest`: smoke test with a small synthetic dataset (does the pipeline run
  end to end).

## Docker / packaging
- This library produces **no image of its own**. It is packaged as an installable
  Python package (e.g. `pyproject.toml`) and installed into the `backend` image
  as a path dependency.
- The backtest must be runnable inside the backend container, e.g.
  `docker compose run --rm backend python -m intelligence.backtest --news ... --price ...`.
- Don't add a service to `docker-compose.yml`; that's backend-core's concern.
