# Shared context (read first, treat as READ-ONLY)

@../README.md
@../contract/CONTRACT.md
@../policy/confirmation-policy.md

> All deliverables must be containerized — see the "Containerization (REQUIRED)"
> section in the root `CLAUDE.md`. This agent owns its own `Dockerfile`.

---

# Agent: backend-core

## Role
The running heart of the system: ingestion, FSM orchestration, persistence,
REST + WS API. Calls `intelligence` as a library.

## Boundaries
- Define the Pydantic counterpart of `contract/CONTRACT.md` HERE = the single
  source of the shapes.
- Don't implement interpretation / analog / backtest logic HERE — call
  `intelligence`.
- Read confirmation thresholds/parameters from `policy/confirmation-policy.md`;
  don't hardcode them. The FSM **structure** is CONTRACT §5.

## Components

### Ingestion adapters — `NewsSource` interface
- Abstract `NewsSource`: `stream() -> AsyncIterator[NewsEvent]`.
- v1: `TreeNewsSource` — websocket `wss://news.treeofalpha.com/ws`.
  Normalize the raw payload into `NewsEvent`. Reconnect + heartbeat + backoff.
  The free tier is delayed; if an API key is present, remove the delay via auth
  (config).
- For the future: `TelegramSource` — **don't write it now**. Just leave the
  interface so that adding a new adapter later breaks nothing.

### Price adapter — `PriceFeed`
- Binance public websocket (kline/trade) + historical klines REST.
- The confirmation engine uses this (micro-range, momentum, volume).

### FSM orchestrator
- `NewsEvent` → `Signal(NEW)` → `interpreter` (→ `ANALYZED`) → `enrichment`
  (add analog) → if `direction≠neutral` and `confidence≥threshold` and the
  event_type is tradable: → `PENDING_CONFIRMATION` (set deadline) → confirmation
  engine watches price → `TRADE_SIGNAL` | `EXPIRED`.
- The confirmation engine reads all threshold/window/filter values from `policy/`.
- On every transition, update the `signals` table + broadcast `signal.updated`
  over WS.

### Persistence
- Postgres + pgvector. SQLAlchemy 2 + Alembic migrations. CONTRACT §10 tables.

### API
- FastAPI: REST (CONTRACT §7) + WS (`/ws/signals`, §8). OpenAPI is generated
  automatically; the frontend consumes it.

### Outcome backfill
- After `TRADE_SIGNAL` / `EXPIRED`, compute the real forward return of signals
  past their deadline and write it to `signals.outcome`. This serves both live
  performance tracking and growing the analog corpus (feed into
  `event_embeddings`).

## Docker
- `docker-compose`: postgres(+pgvector) + backend.
- Postgres port **localhost only**: `127.0.0.1:5432:5432`. Docker bypasses ufw —
  don't expose the DB. The only externally exposed service is the backend HTTP.
