# backend-core

The running heart of Market AI: news ingestion → FSM orchestration → confirmation →
persistence → REST + WebSocket API. Calls the `intelligence` library; reads
confirmation thresholds from `policy/`; shapes come from `contract/CONTRACT.md`.

## Run (Docker, from the repo root)

```bash
cp .env.example .env            # fill ANTHROPIC_API_KEY to enable live ingestion
docker compose up --build       # postgres (pgvector) + backend; migrations run on start
# API:    http://127.0.0.1:8000   (/health, /signals, /backtest/runs, /docs)
# WS:     ws://127.0.0.1:8000/ws/signals
```

Dev (hot reload + source mounts):

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Both Postgres and the backend bind to `127.0.0.1` only. Ingestion stays **off**
unless `ENABLE_INGESTION=true` *and* `ANTHROPIC_API_KEY` is set.

## Layout

```
src/backend/
  settings.py        env/.env config (service/infra only; not policy thresholds)
  schemas.py         re-exports intelligence.contracts as the API shapes (+ WS/health)
  db/                SQLAlchemy async engine, ORM models (§10), repositories
  migrations/        Alembic (async env); 0001 = initial schema + pgvector
  adapters/          NewsSource (TreeNews ws + polling) · PriceFeed (Binance REST)
  fsm/               orchestrator (lifecycle) · backfill (outcomes + corpus)
  analog.py          async pgvector analog enrichment
  api/               REST routes, WS manager, health, DI
  main.py            app factory + lifespan (starts ingestion when enabled)
```

## Architecture notes

- **Single source of shapes.** `schemas.py` re-exports the Pydantic models from
  `intelligence.contracts` (the lowest layer) — FastAPI generates OpenAPI from them.
  CONTRACT §11 literally says "defined in backend-core", but that would require an
  upward dependency from `intelligence` → `backend`; this is the layering-correct
  reading of the same intent (one source, no hand-copied shapes). Proposed §11
  clarification — `CONTRACT.md` is left untouched.
- **Live == backtest.** The confirmation engine reuses
  `intelligence.confirmation.simulate_confirmation` over a recent kline window, so
  the live criteria and the backtest are the same code with the same policy values.
- **News source.** `news_source_mode=poll` (verified REST `/api/history`) is the
  default; the websocket adapter is implemented but the public ws did not stream in
  testing — set `news_source_mode=ws` to use it.

## Test

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ../intelligence && pip install -e ".[dev]"
pytest                                  # unit tests (no DB; in-memory repo + fakes)

# Postgres-backed integration (migrations, JSONB round-trip, pgvector cosine):
docker compose up -d --wait postgres
DATABASE_URL=postgresql+asyncpg://market:market@localhost:5432/market alembic upgrade head
RUN_DB_TESTS=1 DATABASE_URL=postgresql+asyncpg://market:market@localhost:5432/market \
    pytest tests/test_db_integration.py
```
