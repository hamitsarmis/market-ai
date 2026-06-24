# Market AI — News-driven signal system (v1 spec)

## What this is
A system that turns real-time crypto news into structured trade signals, validates
them with technical confirmation, and measures them with backtesting. v1 runs on
crypto; the code is designed to be asset-agnostic and later ported to futures.

## Core loop
Tree News (news) → LLM interpretation (structured signal) → pgvector historical
analog enrichment → confirmation window (price confirmation) → `TRADE_SIGNAL` |
`EXPIRED`. Everything is written to Postgres; the same data feeds the backtest.

## v1 decisions (locked)
- **Asset:** crypto (priority BTCUSDT, ETHUSDT). Free, 24/7.
- **News source:** Tree News — single source, websocket. Telegram is NOT in v1,
  but the `NewsSource` adapter interface is left ready for adding it later.
- **Target news category:** events whose move plays out over minutes —
  especially **macro regime shifts**, exploits/hacks, depegs, regulation.
  Listing-sniping is EXCLUDED (wrong latency class: with an LLM in the loop the
  millisecond race is lost).
- **Price/confirmation:** Binance public websocket + historical klines (free).
- **Confirmation policy:** separate and tunable → `policy/confirmation-policy.md`.

## Architecture: 3 agents + contract
Monorepo. `contract/` is the shared single source of truth; the three agents code
against it.

```
contract/CONTRACT.md            ← single source of truth (schemas, API, FSM)
intelligence/CLAUDE.md          ← interpretation + pgvector + backtest (pure library)
backend-core/CLAUDE.md          ← FastAPI, Postgres/pgvector, WS, FSM, adapters
frontend/CLAUDE.md              ← React dashboard
policy/confirmation-policy.md   ← tunable confirmation rule
```

## Contract-first rule (the most important item)
All three agents treat `contract/CONTRACT.md` as **READ-ONLY**. If a change is
needed, they propose it — they don't edit it silently. The single source of the
shapes is the Pydantic models in backend-core → FastAPI generates OpenAPI from
them → frontend generates a typed client from the OpenAPI. No agent copies the
shapes by hand.

## Build order (keep this order)
1. **Lock the contract** (`contract/CONTRACT.md`).
2. **intelligence**: interpreter + **backtest harness**. Measure edge first.
   If the backtest shows no meaningful signal, polishing the rest isn't worth it.
3. **backend-core**: service + FSM + adapters; calls intelligence as a library.
4. **frontend**: last, once the backend OpenAPI is ready.

## How to drive it with Claude Code
Run each directory as a separate Claude Code session/agent. Each agent touches
only its own directory + `contract/` + (if relevant) `policy/`. The root
`README.md` and `contract/CONTRACT.md` are given to every session's context.

## Tech stack
- **intelligence:** Python 3.12, anthropic SDK (structured output), embeddings
  (Voyage AI or local `bge-m3`), numpy/pandas, pgvector client.
- **backend-core:** FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, asyncpg,
  Postgres 16 + pgvector, uvicorn/websockets.
- **frontend:** React + Vite + TypeScript, Tailwind, `openapi-typescript`, native WebSocket.
- **infra:** Docker Compose.

## Security note (infra)
Never expose Postgres publicly. In Compose, bind the port to localhost only:
`127.0.0.1:5432:5432`. Docker bypasses ufw rules — the only thing that should be
externally reachable is the HTTP service, and put that behind a reverse proxy.
