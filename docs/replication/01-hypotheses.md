# The hypotheses, as questions

Nine tests. Each states the question, the data, and what would count as an answer.

**No results are given.** Do not infer from the ordering, the amount of detail, or the
phrasing which ones survived. Some did not.

Where a modelling choice is left open, it is left open on purpose — those choices are what
the replication is testing. Make one, write it down, and if you can, measure how much it
mattered.

---

## H1 — Does the interpreter's direction call have an edge, per event_type?

The live pipeline reads a crypto headline, and an LLM emits `direction` (bullish/bearish/
neutral), `confidence` (0..1) and `event_type` (macro_regime / exploit / depeg /
regulation / listing / other). The backfiller later writes realized forward returns into
`signals.outcome` at 5m / 15m / 1h / 4h, computed from the NEWS timestamp.

**Question.** For each `event_type` and each confidence threshold, is the direction-adjusted
return positive after costs?

**Data.** Postgres only. Zero API calls, zero LLM calls.

**Watch for.** `outcome` is anchored at the news instant. Ask yourself where the system
actually enters, and whether those are the same price. This distinction is worth more than
anything else in this document.

---

## H2 — Is there a profitable exit rule for the one category that looks best in H1?

Take whichever `event_type` × confidence slice H1 favours. Enter at the news, walk the
post-entry **1-minute Binance klines**, and exit on take-profit, stop-loss, or a max-hold
cap.

**Question.** Does a TP/SL rule beat a fixed-horizon exit, after fees?

**Then attack your own answer, in this order:**

1. **Walk-forward.** Fit the TP/SL grid on the first half of the trades; apply the fitted
   values, untouched, to the second half. Report the second half separately.
2. **Event de-duplication.** Several outlets report one hack. Collapse trades that plausibly
   describe the same underlying event (state your rule) and re-measure.
3. **Cost sweep.** Vary the round-trip cost. Find where the edge crosses zero.
4. **Capacity.** For each trade, fetch the quote volume of its entry minute. Cap position
   size at some share of that. Charge slippage as a function of size ÷ that volume.
   Now report **dollars**, not percent.

**Watch for.** Whether the names carrying the profit are the ones you could put money into.
And whether any trade opened in a minute the exchange recorded zero trades.

---

## H3 — Do Trump headlines produce a tradable spike in crypto?

**Question.** Is the absolute 5-minute move after a Trump-related headline larger than after
an average headline? Restrict to BTCUSDT/ETHUSDT.

**And the charitable version.** If the answer is no, test whether we are simply late: compare
the absolute move in the 5 minutes **before** the headline printed with the 5 minutes after.
If the move happens before the print, it is a latency problem, not an absence of signal.

**Data.** Postgres for the headlines and outcomes; Binance klines for the before-window.

---

## H4 — How often does a big, catchable move happen, and can direction be called on it?

**Question, two parts.**
(a) On BTCUSDT/ETHUSDT, how often does the price move ≥1% / ≥2% / ≥3% within the hour after
a headline? Express it per month.
(b) On exactly those events, how often was the interpreter's `direction` correct?

**Watch for.** Whether the headline caused the move or merely fell inside a window in which
the market was already moving. A multi-part tweet thread is a useful diagnostic.

---

## H5 — Do sell-side analyst actions move US stocks in a tradable way?

Benzinga's archive (via Alpaca) carries headlines like *"Morgan Stanley Downgrades Tesla to
Underweight"*. Direction is stated, not predicted.

**Question.** Entering ~15 seconds after such a headline and holding ≤60 minutes, is there
an edge — separately for upgrades and downgrades?

**Constraints that matter.**
- Report **intraday and overnight separately.** Most analyst notes print pre-market, where
  the move arrives as an opening gap and a 0.5% stop is fiction.
- Restrict to the tickers **Binance lists as equity perps** (`fapi/v1/exchangeInfo`,
  `underlyingType == "EQUITY"`). A signal in a name you cannot trade is not a signal.
- A regex over headlines both over- and under-collects. State how you classify, and
  consider whether an LLM pass changes the sample (e.g. is a credit-rating downgrade an
  analyst downgrade? is "Maintains Underweight" an action?).

---

## H6 — Does the morning's move predict the rest of the day?

**Question.** For a stock, take the move from the 09:30 ET open to 10:00 ET. Enter at 10:00
in that direction when the move exceeds a threshold; exit on TP / SL / the close.

**The trap this test exists to expose.** Pick the symbol *before* you look at its chart. If
you choose a stock because you noticed it moving, you have selected on the outcome. Fix the
rule, then run it across a basket you did not choose, and report each name.

**Also report the underlying null:** correlation between the morning move and the rest of
the day, and how often they share a sign.

---

## H7 — Does the early pre-market move predict the day?

Binance's equity perps trade 24/7. So a position can be taken before the US cash market
opens, in a window most participants cannot act in. That capability is only worth something
if the early move continues.

**Question.** Take the 04:00→07:00 ET move (Alpaca SIP bars include extended hours). Enter at
07:00 in that direction above a threshold; exit TP / SL / close.

**Note.** The signal is measured on the cash tape; execution would be on the perp. State
whether that proxy is defensible for the window you use, and check it on at least one day.

---

## H8 — Macro releases: is the move over before a slow system can act?

CPI, FOMC and NFP print at 08:30 or 14:00 ET. The number is read, not forecast: hotter CPI
is risk-off, a cut is risk-on. But the tape reacts in milliseconds and this pipeline is
~15 seconds behind.

**Question.** Split the reaction into (a) the first minute — which a late system misses —
and (b) the following 29 minutes. Compare their absolute sizes on SPY and QQQ. Then ask
whether the **sign** of the first minute predicts the next 29.

**Finding the release times.** Macro numbers are on a clock. Query the Benzinga wire only in
the 08:25–08:50 and 14:00–14:20 ET windows; scanning two years of the full wire pulls ~1M
headlines and takes hours.

---

## H9 — Trade the move, not the sign: a breakout straddle on macro releases.

If H8 shows volatility is scheduled but its direction is not, then direction need not be
predicted at all. Before the print, arm stop orders at ±buffer around the last price. Ride
whichever side breaks; cancel the other.

**Question.** After fees and slippage, does this pay? Sweep buffer × TP × SL. Report the
whole grid, not the best cell.

**The thing that decides this test.** The release minute's bar frequently touches **both**
triggers. A 1-minute bar cannot say which printed first, and whatever you assume there will
produce whatever answer you assumed. Options: take the worst case, take the best case, drop
those events, or **resolve it with tick data** — Alpaca's free tier serves nanosecond trade
prints (`/v2/stocks/trades`). Only one of those four is not an assumption.

**Instruments.** SPY and QQQ move little even on a macro print. Consider what a 3x
instrument (TQQQ/SQQQ) or a volatility ETF (UVXY) does to the ratio of move to cost —
Binance lists perps for all of them. Then re-ask whether the answer depends on the
instrument or on the method.

**Watch for.** Whether your entry price and your exit evaluation start at the same instant.
If you enter on a tick inside a bar and then evaluate that bar's full high/low, the bar's
favourable extreme is free money that did not exist.
