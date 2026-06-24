# Confirmation policy (TUNABLE)

> This file is intentionally separate. The parameters will change. Code does
> **NOT hardcode** these values; it reads them from here/config. The FSM
> **structure** is fixed in CONTRACT §5; only the thresholds and criteria are
> defined here. The same values are used by both the live orchestrator and the
> backtest (single config source).
>
> **Machine-readable source:** code reads the values from
> [`confirmation-policy.yaml`](./confirmation-policy.yaml) (loaded by
> `intelligence.config.load_policy`). This Markdown is the human rationale; the
> YAML is authoritative for the numbers. Keep the table below in sync with it.

## Trigger
An `ANALYZED` signal transitions to `PENDING_CONFIRMATION` when:
- `direction ≠ neutral`
- `confidence ≥ min_confidence`
- `event_type ∈ tradable_event_types`

## Confirmation window
- A duration of `window_seconds` is granted.
- When the window opens, `confirm_deadline = now + window_seconds`.

## Confirmation criteria (all must pass)
1. **Micro-range breakout:** price breaks the pre-news reference range in the bias
   direction.
   - reference range: the last `pre_news_lookback_seconds`
   - noise buffer: `breakout_buffer_bps`
2. **Momentum filter:** short-term momentum at the breakout moment is in the bias
   direction (`momentum_lookback_seconds`).
3. **Volume filter:** volume at the breakout moment is ≥ `volume_mult` times the
   recent average.

## Outcome
- If all pass before the deadline → `TRADE_SIGNAL` (fill ConfirmationResult).
- If the deadline passes → `EXPIRED`.

## Parameters (v1 defaults)
| param | default | note |
|-------|---------|------|
| `min_confidence` | 0.6 | trigger threshold |
| `tradable_event_types` | `[macro_regime, exploit, depeg, regulation]` | `listing` EXCLUDED |
| `window_seconds` | 180 | tune between 2–5 min |
| `pre_news_lookback_seconds` | 300 | reference range |
| `breakout_buffer_bps` | 5 | breakout noise buffer |
| `momentum_lookback_seconds` | 60 | momentum window |
| `volume_mult` | 1.5 | volume multiplier |

## Alignment with backtest
The backtest harness takes these parameters as-is and simulates confirmed
signals. When you change a parameter, both the live system and the backtest must
use the same value — the values are read from a single config file, not copied to
two places.
