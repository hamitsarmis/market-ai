# Market AI — root context

> Auto-loaded by Claude Code for every session in this repo (root + any
> subdirectory). It imports the shared docs and states the rules that apply to
> all three agents.

## Shared context (read first, treat as READ-ONLY)
@README.md
@contract/CONTRACT.md
@policy/confirmation-policy.md

## Contract-first rule
All three agents treat `contract/CONTRACT.md` as the single source of truth and
READ-ONLY. If a change is needed, propose it — do not edit it silently. Shapes
are owned by backend-core's Pydantic models → FastAPI emits OpenAPI → frontend
generates a typed client. No agent hand-copies the shapes.

## Build order (keep this order)
1. Lock the contract (`contract/CONTRACT.md`).
2. `intelligence`: interpreter + **backtest harness**. Measure edge first.
3. `backend-core`: service + FSM + adapters; calls `intelligence` as a library.
4. `frontend`: last, once the backend OpenAPI is ready.

## Agent workspaces
- `intelligence/CLAUDE.md` — interpretation + pgvector + backtest (pure library)
- `backend-core/CLAUDE.md` — FastAPI, Postgres/pgvector, WS, FSM, adapters
- `frontend/CLAUDE.md` — React dashboard

Each agent works ONLY inside its own directory + `contract/` + `policy/`.

## Containerization (REQUIRED)
Everything must be Dockerized. There is no "run it on the host" path — the whole
stack runs via Docker Compose from the repo root.

Topology — `docker-compose.yml` at the repo root with these services:
- **postgres** — a pgvector-enabled image (e.g. `pgvector/pgvector:pg16`).
  Bind the port to localhost only: `127.0.0.1:5432:5432`. Docker bypasses ufw, so
  never publish the DB on `0.0.0.0`. Named volume for data. Add a healthcheck.
- **backend** — built from `backend-core/Dockerfile` (Python). The `intelligence`
  library is installed INTO this image (path dependency, e.g. `pip install
  ./intelligence` or a workspace install); it is NOT a separate runtime service.
  Exposes HTTP (e.g. 8000). For local dev bind `127.0.0.1:8000:8000`; in prod put
  it behind a reverse proxy. `depends_on` postgres being healthy. Runs Alembic
  migrations on start.
- **frontend** — built from `frontend/Dockerfile`. Multi-stage: Node build →
  static assets served by nginx for prod. A `docker-compose.dev.yml` override may
  run the Vite dev server with hot reload.

Rules:
- Each service owns its own `Dockerfile` in its directory.
- Secrets via `.env` (e.g. `ANTHROPIC_API_KEY`, DB credentials, optional Tree
  News API key). Never commit `.env`; provide a committed `.env.example`.
- Provide `docker-compose.yml` (prod-ish) and an optional `docker-compose.dev.yml`
  (hot reload, source mounts).
- `intelligence` produces no image of its own — it is a dependency of `backend`.
- The backtest harness in `intelligence` must be runnable inside the backend
  image (e.g. `docker compose run --rm backend python -m intelligence.backtest ...`).
