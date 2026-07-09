# Comparison After Opening the Seal

Independent results were committed first in `7e25725` (`Add independent replication results`).

## Summary

My blind run agrees with the sealed report on the broad answer: almost none of the nine
hypotheses supports a deployable trading strategy after costs, latency, event dependence,
and capacity are made explicit.

The agreement is strongest on H3, H6, H8, and H9 direction/volatility separation. The
largest disagreement is H1/H2: my blind H1 selected the highest fixed-horizon table cell
(`listing`, confidence >= 0.8, n=2), while the sealed run selected `exploit` via a TP/SL
strategy grid with n=43. That is a modelling-choice disagreement, not a discovered bug:
my selector was too literal and allowed a two-trade cell to dominate the next step.

## H1 - Direction Edge by Event Type

Independent: most fixed-horizon, news-anchored direction-adjusted returns are negative
after 10 bps. The best cell was `listing` confidence >= 0.8 at 1h, n=2, mean +7.367%.
The only meaningful larger slice with a hint of strength was `exploit` confidence >= 0.6
at 5m, n=43, mean +0.039%; at 1h it was -0.065%.

Sealed: `exploit` confidence >= 0.6, n=43, has +8.03% using a TP/SL exit, but the live
confirmation-entry version collapses from +9.14% dashboard P&L to -11.09%.

Verdict: confirmed as a zero-latency upper-bound screen only; refuted as a live-entry
direction edge. The H1/H2 handoff should require a minimum sample size and should not let
n=2 choose the strategy class.

## H2 - Exit Rule for the Best Crypto Slice

Independent: because H1 chose the n=2 listing cell, H2 was not informative. Fixed 60m
mean was +7.556%, but the capacity proxy produced only +$19.48 at min($10k, 1% of tape).

Sealed: on the intended exploit slice, the in-sample TP/SL result is real in percent
(+8.03%), fails walk-forward (-0.34%), crosses zero around 20-30 bps, and becomes about
$33 or negative after capacity/de-duplication.

Verdict: confirmed in direction: percent edge is capacity-bound to approximately zero.
My H2 is undecidable for the intended exploit question because my H1 selector picked an
underpowered two-event slice.

## H3 - Trump Headlines

Independent: Trump BTC/ETH headlines moved less than average after print: 0.097% versus
0.118%; pre-print move was 0.105%.

Sealed: 0.097% versus 0.119%, and before/after ratio 1.03x.

Verdict: confirmed refuted. There is no tradable Trump-headline spike in this data.

## H4 - Big Moves and Direction

Independent: big BTC/ETH moves are common, but direction calls on >=1%, >=2%, >=3% 1h
moves were only 25.7%, 16.7%, and 20.0% correct.

Sealed: big moves are common, but direction was 57/112 = 51% on its event-collapsed >=1%
set.

Verdict: confirmed that volatility exists and directional prediction does not. The exact
accuracy differs because I counted all BTC/ETH headlines inside moving windows, while the
sealed run collapsed thread/event dependence more aggressively.

## H5 - Analyst Actions

Independent: finite 2026 pass over detected Binance equity-perp names found upgrades and
downgrades both slightly negative over 60 minutes: -0.055% and -0.056%.

Sealed: broader two-year work found no upgrade edge, a suspicious monotone downgrade grid,
and then showed it cannot be validated on Binance because only five downgrade events have
perp price paths.

Verdict: undecidable with this data on the venue. My shorter baseline supports the sealed
caution but did not reproduce the two-year downgrade grid.

## H6 - Morning Continuation

Independent: across the Binance equity-perp basket, morning/rest-of-day sign agreement
was roughly coin-flip and correlations were small (-0.122 to +0.087).

Sealed: a selected AMD result was strong, but the out-of-symbol basket failed: 6/17
positive, mean -2.12%, median -6.50%; null correlation +0.063 and same sign 49%.

Verdict: confirmed refuted as a general rule. Single-symbol wins are selection-sensitive.

## H7 - Early Pre-Market Continuation

Independent: small 2026 cash-tape proxy pass showed mixed results, including positive
means for GOOGL, META, and MSFT, but I explicitly did not validate the cash/perp proxy.

Sealed: not completed; one AMD day was positive but not evidence.

Verdict: undecidable. Neither run validated the venue/proxy relationship well enough.

## H8 - Macro Releases

Independent: on 10 2026 releases, post-first-minute absolute moves were larger than the
first minute for SPY/QQQ/TQQQ, while first-minute sign agreement was 40-50%.

Sealed: over 126 releases, next-29-minute absolute moves were 3.30x/3.86x the release
minute for SPY/QQQ; first-minute sign was worthless.

Verdict: confirmed. The move is not over after one minute, but the first-minute sign is
not a directional signal.

## H9 - Macro Straddle

Independent: coarse bar-level worst-case straddle cells were negative for SPY, QQQ, and
TQQQ. I did not tick-resolve UVXY.

Sealed: SPY/QQQ/TQQQ/SQQQ bar-level grids were all negative. UVXY only looked positive
under an ambiguity assumption; tick resolution turned it negative with 0/9 cells positive.

Verdict: confirmed refuted for the tested instruments; UVXY specifically remains sealed-run
dominant because my run did not fetch tick prints. The important agreement is that bar
ambiguity cannot be allowed to decide the answer.

## What Neither Run Fully Checked

- A full, tick-resolved H9 replication for UVXY by an independent implementation.
- A venue-validated H5 downgrade test on actual Binance equity-perp history.
- A robust H7 cash/perp basis check across many pre-market sessions.
- Confirmation-latency H1 returns recomputed directly from market data for every signal,
  rather than treating `outcome` as a zero-latency upper bound.
- Capacity with order-book depth rather than entry-minute quote-volume proxies.
