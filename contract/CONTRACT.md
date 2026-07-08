# CONTRACT — single source of truth

> This file is **READ-ONLY**. All three agents code against it. If a change is
> needed, propose it — don't edit silently. The owner of the shapes is the
> Pydantic models in backend-core; this file is the agreement those models honor.

---

## 1. NewsEvent (normalized news)
`NewsSource` adapters convert the raw source into this.

| field | type | note |
|-------|------|------|
| `id` | str | source-internal id or content hash |
| `source` | str | `"tree_news"` |
| `received_at` | datetime (UTC) | the moment we received it |
| `published_at` | datetime \| null | source's timestamp |
| `title` | str | headline |
| `body` | str \| null | body/summary |
| `symbols` | list[str] | if the source tagged them |
| `url` | str \| null | |
| `raw` | dict | raw payload (audit/debug) |

## 2. InterpretedSignal (LLM structured output) — keep it FLAT
The LLM returns exactly this (tool use / JSON schema). **No nested objects**
(avoid the past schema-complexity issues).

| field | type |
|-------|------|
| `impact` | `"high" \| "medium" \| "low"` |
| `event_type` | `"macro_regime" \| "exploit" \| "depeg" \| "regulation" \| "listing" \| "other"` |
| `instrument` | str (e.g. `"BTCUSDT"`) |
| `direction` | `"bullish" \| "bearish" \| "neutral"` |
| `confidence` | float (0..1) |
| `horizon` | `"intraday" \| "swing"` |
| `rationale` | str (single sentence) |

> The `listing` label is recognized but v1 policy does not act on it (see policy).

## 3. AnalogStats (pgvector enrichment output)
| field | type | note |
|-------|------|------|
| `k` | int | requested number of analogs |
| `sample_size` | int | actually found |
| `mean_return` | dict[str,float] | horizon→mean return, e.g. `{"5m":..,"15m":..,"1h":..,"4h":..}` |
| `hit_rate` | dict[str,float] | horizon→% positive |
| `dispersion` | dict[str,float] | horizon→std |

> `sample_size` is always returned. If it's small, confidence is lowered; this is
> not hidden.

## 4. Signal (full lifecycle record — DB + API)
| field | type |
|-------|------|
| `id` | uuid |
| `news_event_id` | str |
| `title` | str | news headline (denormalized from NewsEvent for display) |
| `url` | str \| null | link to the source article (denormalized from NewsEvent) |
| `instrument` | str |
| `direction` | `"bullish" \| "bearish" \| "neutral"` |
| `confidence` | float |
| `event_type` | (see §2) |
| `analog` | AnalogStats \| null |
| `state` | SignalState (§5) |
| `created_at` / `updated_at` | datetime |
| `confirm_deadline` | datetime \| null |
| `confirmation` | ConfirmationResult (§6) \| null |
| `outcome` | dict \| null | realized forward return, filled in later |

## 5. SignalState (FSM)
```
NEW → ANALYZED → PENDING_CONFIRMATION → ( TRADE_SIGNAL | EXPIRED )
```
- `NEW`: news received, not yet interpreted
- `ANALYZED`: LLM has interpreted + analog added
- `PENDING_CONFIRMATION`: bias exists, waiting for price confirmation (until deadline)
- `TRADE_SIGNAL`: policy satisfied, confirmation arrived
- `EXPIRED`: window elapsed / neutral / low confidence / non-tradable event_type

> The FSM **structure** is fixed here. The transition **thresholds and criteria**
> live in `policy/confirmation-policy.md` and are tunable.

## 6. ConfirmationResult
| field | type |
|-------|------|
| `confirmed` | bool |
| `confirmed_at` | datetime \| null |
| `trigger` | str \| null (which criterion fired) |
| `price_at_signal` | float \| null |
| `price_at_confirm` | float \| null |

## 7. REST API
- `GET /signals?state=&event_type=&instrument=&limit=` → `Signal[]`
- `GET /signals/{id}` → `Signal`
- `GET /backtest/runs` → `BacktestRun[]`
- `GET /backtest/runs/{id}` → `BacktestReport`
- `GET /strategy` → `StrategyConfig`  (active strategy definition; the dashboard shows it)
- `GET /health`

`StrategyConfig` (the one validated strategy, single-sourced from
`policy/exploit-strategy.yaml`; read by the backtest AND served here so shown ==
measured):
| field | type |
|-------|------|
| `name` | str |
| `event_type` | (see §2) |
| `min_confidence` | float (0..1) |
| `entry` | `"news" \| "confirmation"` |
| `take_profit` | float (fraction, e.g. 0.012) |
| `stop_loss` | float (fraction, e.g. 0.005) |
| `max_hold_min` | int |
| `fee_roundtrip` | float (fraction) |
| `backtest_net` | float (validated total net) |
| `backtest_n` | int |
| `backtest_date` | str |

OpenAPI is generated automatically by the backend; the frontend derives a typed
client from it.

## 8. WebSocket (server → client)
- URL: `/ws/signals`
- Messages (JSON, distinguished by the `type` field):
  - `{"type":"signal.created", "signal": Signal}`
  - `{"type":"signal.updated", "signal": Signal}`  (includes state changes)
- No client→server commands in v1; the client listens passively.

## 9. Backtest types
- `BacktestRun`: `id`, `created_at`, `params` (dict), `dataset_ref`
- `BacktestReport`: `run_id`, `by_event_type: dict[event_type → Metrics]`, `overall: Metrics`
- `Metrics`: `sample_size`, `mean_return` (horizon→float), `hit_rate` (horizon→float),
  `profit_factor` (horizon→float; gross profit ÷ gross loss, >1 profitable),
  `max_drawdown` (horizon→float; max peak-to-trough decline of the equity curve, 0..1),
  `sharpe_ratio` (horizon→float; per-signal mean÷std, risk-free 0, not annualized),
  `confidence_return_corr` (float)

## 10. Data model (Postgres + pgvector)
Tables: `news_events`, `signals`, `event_embeddings`, `backtest_runs`, `backtest_reports`.

`event_embeddings` (live analog retrieval AND backtest seed use the SAME table):
| column | type |
|--------|------|
| `id` | uuid |
| `news_event_id` | str |
| `embedding` | `vector(N)` (pgvector) |
| `instrument` | str |
| `event_type` | str |
| `fwd_return_5m/15m/1h/4h` | float |
| `occurred_at` | datetime |

Index: `ivfflat` or `hnsw` once the corpus grows. Distance: cosine (`<=>`).

## 11. Shape ownership
Pydantic models are defined in backend-core = single source. `intelligence`
imports the same types (or they're shared as a contract types package).
`frontend` generates them from OpenAPI. No one hand-copies the shapes.
