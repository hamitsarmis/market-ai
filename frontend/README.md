# frontend

React + Vite + TypeScript + Tailwind dashboard. **Display only** — it consumes the
backend contract and shows it; no business logic, no FSM decisions.

## Two screens

- **Live feed** — seeds from `GET /signals`, then stays current over `/ws/signals`
  (reconnect + backoff). Each signal is a card: instrument, color-coded direction,
  confidence, `event_type` + `state` badges, a countdown while
  `PENDING_CONFIRMATION`, and the analog summary ("5 similar · 1h avg +0.4% · 4/5 up").
  Filters: state, event_type, instrument.
- **Backtest** — `GET /backtest/runs`, select one → `GET /backtest/runs/{id}`;
  per-`event_type` metrics table (sample_size, hit_rate, mean return per horizon,
  confidence↔return correlation) + a diverging bar chart. Honest about thin data.

## Contract types (no hand-copying)

Types are generated from the backend OpenAPI:

```bash
npm run gen:types   # openapi.json -> src/api/schema.d.ts
```

`openapi.json` is a committed snapshot of the backend spec (refresh it with
`docker compose run --rm backend python -c "import json,backend.main as m; print(json.dumps(m.create_app().openapi()))" > frontend/openapi.json`).

## Dev

```bash
npm install
cp .env.example .env        # VITE_API_BASE_URL / VITE_WS_URL
npm run dev                 # http://localhost:5173
npm run build               # tsc --noEmit + vite build
```

## Config (never hardcoded)

API base + WS URL resolve in this order: **runtime `env.js`** (prod container) →
**Vite `import.meta.env`** (dev) → localhost default. The WS origin is derived from
the API base if not set explicitly.

## Docker

Multi-stage build (Node → static assets served by nginx). At container start an
entrypoint writes `env.js` from `API_BASE_URL` / `WS_URL`, so the same image points
at any backend without rebuilding.

```bash
# from the repo root
docker compose up --build              # http://127.0.0.1:5173
docker compose -f docker-compose.yml -f docker-compose.dev.yml up  # Vite hot reload
```
