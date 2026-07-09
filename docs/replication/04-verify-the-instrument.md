# Calibrate the instrument before you trust its readings

Every conclusion in this repo — including every *negative* one — depends on a measurement
harness being correct. A harness that is blind reports "no edge" on everything, and a
harness that is credulous reports an edge on noise. Both look like diligence.

So before replicating any hypothesis, check the tools against data whose answer you already
know.

## Known-answer test 1: pure noise must return nothing

Generate a synthetic price series with no drift — a random walk — and synthetic "events" at
random timestamps with random directions.

Feed it through your exit simulator, your grid sweep, your statistics.

**Expected:** the baseline is ≈ −(fee × n). Profit factor ≈ 1 before fees, <1 after. The
grid has roughly as many positive cells as negative, scattered, with no monotone structure.

**If your harness reports a profitable cell here, it is wrong**, and you can find the bug by
asking which of the ten rules in `03-decision-rules.md` it is violating. The usual culprits:
an entry that peeks at the bar it is inside, or a "best cell" being reported as the result.

## Known-answer test 2: a planted edge must be found

Same synthetic series, but now: after each event, add a drift in the event's direction —
say +0.5% over the next 20 bars, plus noise.

**Expected:** the baseline is clearly positive. TP/SL cells are positive nearly everywhere.
The grid is monotone in the direction you would predict from how you planted the drift.

**If your harness reports no edge here, it is blind**, and every negative result you produce
is meaningless.

`intelligence/synthetic.py` in this repo already builds a planted-edge dataset for the
backtest path; you may use it for the crypto side, or write your own. Do not reuse my exit
simulator to validate my exit simulator.

## Known-answer test 3: reconcile two independent paths

Take one hypothesis and compute it twice, with implementations that share no code — for
instance, once with a script that pulls klines directly and once through the repo's live
engine. Then compare trade-by-trade, not just the total.

Two implementations agreeing on the same wrong number is possible only if they share the
error. Two implementations disagreeing tells you exactly where to look: entry price, entry
timestamp, fee side, or direction sign.

## Known-answer test 4: verify one trade by hand, without code

Pick a single trade. Fetch the raw klines from the exchange. On paper:

- what was the entry price, and at what timestamp?
- when did the take-profit or stop level first trade?
- what did you pay in fees?
- what could you have sized the position at, given that minute's quote volume?

If the harness's number for that trade differs from the hand calculation, the harness is
wrong, however elegant its output.

## Sanity anchors you can check outside this repo

- open BONKUSDT on any chart, find 2026-07-06, and look at the traded value in the minute
  the hack was reported. Then ask what fraction of it you could take.
- open SPY on a CPI day and measure the 08:30–09:00 range yourself.
- pull one release's trade prints and see with your own eyes which side crossed first.

None of these require trusting my code, or this document.

---

An instrument that has not been calibrated cannot exonerate a strategy, and it cannot
condemn one either. If you find that the harness fails test 1 or test 2, stop, fix it, and
re-run **everything** — including the results in the sealed file.
