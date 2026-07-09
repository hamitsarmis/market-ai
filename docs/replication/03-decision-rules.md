# What counts as an edge — fix this before you measure

Every rule below exists because a plausible-looking result died on it. They are stated in
advance so that "is this an edge?" cannot be argued after seeing the number.

---

## 1. The baseline is the honest number; the best cell is not

If you sweep a grid of exit parameters (TP × SL), the maximum over that grid is biased
upward by the sweep itself. Reporting it as "the strategy returns X%" is selection bias.

**Report instead:**
- the **unfitted baseline** (one exit rule you chose before looking), and
- **how many of the grid's cells are net-positive**, and
- **whether the grid is monotone** — does net improve smoothly as TP widens, or is one
  lucky cell surrounded by losers?

A grid where 15 of 16 cells are positive and net rises monotonically with TP is evidence.
A grid where 1 cell is positive is a coincidence with a name.

But note the mirror-image error: a *negative* baseline does not settle the question either.
A fixed 5-minute exit can be simply the wrong exit for a move that keeps running. Both the
baseline alone and the best cell alone can mislead, in opposite directions.

## 2. Walk-forward, or it is in-sample

Fit the parameters on the first half of the events. Apply them, untouched, to the second
half. **Only the second half counts.**

If the parameters you publish were chosen with knowledge of the data you evaluate them on,
the number is circular — even if every cell of the grid is positive.

## 3. Independent events, not headlines

One hack is reported by five outlets over two days. Counting those as five trades inflates
`n`, and if the event was profitable it inflates the total too. Collapse them (e.g. one
instrument-day = one event) and re-measure.

`n = 43 trades` may be `n = 24 events`. Say which.

## 4. Percent hides size — price it in dollars

A 1.1% gain on a trade you could size at $330 is $3.63.

For each trade, take the **quote volume of its entry minute**. Cap your position at some
share of it (1% is already aggressive for a taker order that must also exit). Charge
slippage as a function of `size ÷ that volume`. Then sum **dollars**.

A strategy whose winners are illiquid and whose losers are liquid can be positive in
percent and negative in dollars. Check.

Also: if a trade's entry minute recorded **zero trades on the exchange**, there was no fill.
Not a small fill — no fill. Count how much of the headline result rests on such trades.

## 5. Costs, in this order

1. **Exchange fee**, on the right product. Futures ≠ spot.
2. **Slippage**, which no fee schedule includes. Sweep it: at what round-trip cost does the
   edge cross zero? If the answer is 20–30bps, the edge does not survive a real fill in a
   news minute.
3. **Impact**, if your size is a meaningful share of the tape.

## 6. Never let an assumption decide the answer

When a 1-minute bar spans both your entry triggers, its internal order is unknowable at
that resolution. Assuming the favourable order makes every straddle backtest profitable;
assuming the adverse one makes every straddle backtest lose. **Both are answers you wrote
yourself.**

Either resolve it with finer data (tick prints are free here), or report **both bounds** and
say the method cannot decide.

The same applies to any modelling choice that moves the result more than the result itself:
name it, bound it, or resolve it.

## 7. Do not let a bar you entered inside pay you

If you enter partway through a minute and then evaluate that same minute's high and low for
your take-profit, you are collecting an extreme that may have printed before you were in.
Evaluate exits from the **next** bar, or from your entry tick forward. This mistake flatters
every intrabar strategy, and it is easy to make twice.

The mirror case: the bar *containing* a news timestamp began up to 59 seconds earlier. Its
range includes pre-news price action. A stop that "fires" there fired before the trade
existed.

## 8. Out-of-symbol, not just out-of-sample

If you noticed a stock because it moved 7%, you selected on the outcome. Fix the rule and
run it across a basket chosen for liquidity, not for having moved. Report **every name**,
not the mean.

A rule that works on the symbol that inspired it and fails on sixteen others is a story
about that symbol.

## 9. Direction and volatility are different claims

"Big moves happen" and "we know which way" are separate, and only the second is tradable
directionally. Measure them separately. If moves are large and the sign is a coin flip, the
correct instrument is not a directional trade — and then you must show that the
volatility-capturing structure clears its own costs, which is a fresh test, not a corollary.

## 10. State what the number is anchored to

A return computed from the news instant is not achievable by a system that enters after a
confirmation delay. Before quoting any P&L, answer: *at what price, at what moment, could
this position actually have been opened?*

If the answer is "the price at the moment the news existed", the number is an upper bound on
a system with zero latency, and should be labelled as such.

---

## The shape of an acceptable claim

> On *these events* (n=…, collapsed to … independent events), entering at *this price at
> this moment*, exiting by *this rule fixed in advance*, after *these costs*, over *this
> period*, the result was …%, which is …\$ at a position size of …, and the parameters were
> fitted on data that excluded the evaluation set.

Anything shorter is probably hiding one of the ten rules above.
