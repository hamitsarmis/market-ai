# Independent replication — read this first

Another agent (or person) is asked to redo the measurements in this repo **from scratch**
and see whether they reach the same conclusions. The point is not to check my arithmetic.
It is to check whether an independent implementation, making its own choices, lands in the
same place.

## Ground rules

1. **Do not open `RESULTS-SEALED.md` until you have your own numbers written down.**
   It contains my results and the mistakes I made. Reading it first anchors you, and an
   anchored replication is worthless. Write yours, then compare.

2. **Do not read `research/*.py` before implementing.** Those are my implementations. If
   you copy them you inherit my bugs, and agreement means nothing. Use them afterwards to
   explain any disagreement.

3. **Implement from `01-hypotheses.md` alone.** It states each question, the data, and the
   decision rule — deliberately no numbers, no expected direction, no hints about which
   ones "worked".

4. **Where a choice is not specified, make your own and write it down.** Entry price,
   fill assumptions, how you treat duplicate news about one event — these are exactly the
   choices that decide the answer. If we chose differently and got different results,
   that is the most useful thing this exercise can produce.

5. **Record every number you get, including the ones you throw away.** A hypothesis that
   looks profitable at first and dies under a robustness check is the normal case here,
   not the exception.

## What you have

- Postgres (`docker compose up -d postgres`) with ~4.6k crypto news events and the
  signals derived from them: `signals` (event_type, direction, confidence, outcome) and
  `news_events` (title, timestamps). See `02-data-sources.md`.
- Alpaca free-tier keys in `.env` (`ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`) — Benzinga
  news archive back to 2015, 1-minute SIP bars, and nanosecond trade prints. All free,
  queries must end ≥15 minutes in the past.
- Binance public API — no key needed. Spot klines, USDⓈ-M perp klines, and
  `fapi/v1/exchangeInfo` (which lists ~105 equity perps under `underlyingType == "EQUITY"`).

## What "an edge" means here

`03-decision-rules.md` fixes this in advance, because otherwise every result can be
argued into a win. Read it before you measure anything. It is the part of this exercise I
am least sure I applied consistently, and the part where a second opinion is worth most.

## Output

Write your findings to `docs/replication/RESULTS-INDEPENDENT.md` in the same shape as the
hypothesis list. Then, and only then, open the sealed file and write a third document
comparing the two: where you agree, where you differ, and — most importantly — whether any
difference comes from a bug in one of the implementations or from a defensible modelling
choice.

If you find that I was wrong, say so plainly. That is the outcome this repo needs most.
