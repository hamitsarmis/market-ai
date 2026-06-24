# Shared context (read first, treat as READ-ONLY)

@../README.md
@../contract/CONTRACT.md
@../policy/confirmation-policy.md

> All deliverables must be containerized — see the "Containerization (REQUIRED)"
> section in the root `CLAUDE.md`. This agent owns its own `Dockerfile`.

---

# Agent: frontend

## Role
React dashboard. Live signal feed + backtest results. **No business logic** —
only display and contract consumption.

## Boundaries
- Generate types from the backend OpenAPI (`openapi-typescript`). Don't copy shapes.
- Don't make business decisions (thresholds, FSM transitions) — show what the
  backend provides.
- While the backend isn't ready, develop against a mock OpenAPI.

## Stack
React + Vite + TypeScript, Tailwind, native WebSocket, `openapi-typescript` client.

## Screens

### 1. Live signal feed
- Listen to `/ws/signals`. Each signal is a card:
  - title (news), `instrument`, `direction` (color coded), `confidence`,
    `event_type` badge
  - `state` badge (NEW / ANALYZED / PENDING_CONFIRMATION / TRADE_SIGNAL / EXPIRED)
  - if `PENDING_CONFIRMATION`, a countdown based on `confirm_deadline`
  - analog summary: e.g. "5 similar events · 1h avg +0.3% · 4/5 up"
- Filters: `state`, `event_type`, `instrument`.

### 2. Backtest viewer
- `GET /backtest/runs` → list; select a run → `GET /backtest/runs/{id}` → report.
- Per `event_type` table: `sample_size`, `hit_rate`, avg return (per horizon),
  confidence–return correlation. With a simple chart alongside.
- This screen shows "is there an edge"; present it clearly and honestly, don't
  dress it up.

## Design
Clean, information-dense, dark mode. Real-time readability is the priority.

## Docker
- Own `Dockerfile`, multi-stage: Node build stage → static assets served by nginx
  in the final stage (prod).
- A `docker-compose.dev.yml` override may instead run the Vite dev server with
  hot reload and a source mount.
- Read the API base URL and WS URL from env (build-time or runtime config), never
  hardcode `localhost:8000`.
