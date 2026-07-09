# SEALED — do not read until your own numbers are written down

If you are the replicating agent and you have not yet produced
`RESULTS-INDEPENDENT.md`, close this file. Reading it first destroys the only thing this
exercise produces.

Everything below is what I measured on 2026-07-09, and the mistakes I made getting there.

---

## H1 — direction edge by event_type (crypto, Postgres)

News-anchored, futures fee 0.10% round trip.

| event_type | conf | n | best TP/SL net | PF |
|---|---|---|---|---|
| exploit | ≥0.6 | 43 | **+8.03%** | **2.07** |
| macro_regime | ≥0.7 | 94 | −8.29% | 0.65 |
| macro_regime | ≥0.6 | 416 | −34.51% | <1 |
| regulation | ≥0.7 | 52 | −4.24% | 0.64 |
| regulation | ≥0.6 | 243 | −26.08% | 0.53 |
| depeg | ≥0.6 | 2 | — | unmeasurable |

Only `exploit` has PF>1. The pattern across all categories: average win sizes are similar
(+0.13% to +0.60%); what differs is **how often** the direction is right — exploit 60%,
regulation 21–37%, macro 28–30%.

**The measurement error that dwarfs all of this.** `outcome` is anchored at the news
instant, but the live FSM enters at `price_at_confirm`, ~30–150s later. Across the 73
confirmed trades the entry lag is **+0.177%/trade → +12.93% of unattainable profit**. The
dashboard showed win 67%, PF 3.07, +9.14%. Entering where the bot actually enters, with
fees: **win 16%, PF 0.29, −11.09%**.

## H2 — the exploit strategy, attacked

Published (in-sample, TP 1.2% / SL 0.5% / 60m): n=43, 9 tp / 11 sl / 23 time, +8.03%, PF 2.07.
Two independent code paths (a research script and the live backend engine) agree exactly on
this once the entry definition is the same. That agreement is the one strong signal in this
document.

Then:

| attack | result |
|---|---|
| walk-forward (fit 1st half, trade 2nd) | fitted knobs → **−0.34%, PF 0.95** out-of-sample |
| event de-dup (instrument-day) | 43 trades → **24 events**; +5.85%, PF 2.90 |
| cost sweep | edge crosses zero between **20 and 30 bps** round trip |
| capacity, 1% of tape, $10k target | **+$33** on $60,908 deployed (ROI +0.05%) |
| capacity, zero slippage | +$92 |
| de-duped, in dollars | **−$27** |

Max deployable at 1% of the entry minute: BONK $330, ADA $76, ETHFI $52, GNO $2, RUNE $1.
The only names that take real size are ETHUSDT ($2.6k) and BTCUSDT ($5.8k) — and BTC loses
(−$24). **Five trades opened in minutes with zero exchange trades**, contributing +0.74% of
the headline.

Restricting to liquid entry minutes: ≥$100k → n=16, +2.99%; ≥$500k → n=4, **−0.16%, PF 0.87**.
De-duped and liquid: dollars go negative.

Verdict: the edge is real in percent and capacity-bound to approximately zero.

## H3 — Trump

| bucket | mean \|5m move\| |
|---|---|
| every headline (BTC/ETH) | 0.119% |
| mentions Trump | 0.097% |
| Trump + policy word | 0.099% |

Trump headlines move **0.83x** an ordinary headline. Direction on them: 53%.

Before/after test: |move| in the 5m **before** the print is **1.03x** the 5m after (n=180).
We are not late. There is nothing there.

## H4 — big moves and direction

On BTC/ETH, within the hour after a headline: ≥1% **480×/month**, ≥2% 120×, ≥3% **52×/month**.
Moves are abundant.

On the 112 headlines followed by a ≥1% move, the interpreter's direction was right **57/112
= 51%**.

The headlines do not cause the moves. A 12-tweet Ethereum thread has all 12 tweets
inheriting the same −4.24% window.

## H5 — analyst actions on US stocks

Only **7% of upgrade headlines and 4% of downgrades** name a ticker Binance lists as a perp.

Inside that tradable universe, 1 year, honest unfitted baseline:

| | intraday | overnight |
|---|---|---|
| upgrade | n=78, PF 0.47 | n=135, PF 0.83, **0/16 grid cells positive** |
| downgrade | n=21, PF 0.71 | n=38, PF 1.54 |

Over 2 years, `downgrade` intraday: baseline PF 0.51 but **15/16 grid cells positive**,
median cell +5.38%, and **monotone in both axes** — net improves as TP widens and as SL
widens. That shape says the post-downgrade drop keeps running and a 5m exit cuts winners
short. `downgrade` overnight, at 2 years: **0/16 cells** — the 1-year positive was a
small-sample artifact of thin premarket SIP bars.

It cannot be validated on the venue: of 144 downgrade events over 2 years, **5** have a
Binance perp price path (the perps were listed in May–June 2026).

The apparent upgrade edge at 45 days (PF 1.51) lived in **non-Binance names** and was
outlier-driven (top 3 trades = 56% of P&L).

LLM-cleaned sample: 615 bearish-gated headlines labelled by `claude -p`; the labels are
correct on the hard cases (a Moody's *credit* downgrade → other; "Maintains Underweight" →
other; "Turns bearish" → analyst_downgrade). Measurement on the cleaned sample was not
completed.

## H6 — intraday momentum

AMD, 2 years: ≥5% days happen 1.4×/month. Enter at 10:00 in the direction of the
09:30–10:00 move (≥1%), TP 3% / SL 1.5%: **+22% over 232 trades, 9/9 grid cells positive.**

AMD was chosen because it had been moving. Fixing that rule and running it on 17 other names
for one year:

**6/17 net-positive. Mean −2.12%, median −6.50%.** INTC +31.63%, TSLA +22.54% … SMCI
−23.50%, AVGO −21.66%, MRVL −20.88%. AMD itself over that same year: +3.15%.

The null: correlation(morning, rest of day) = **+0.063**; same sign 49% of sessions.

## H7 — pre-market continuation

Not completed — it competed with another job for the rate limit and was killed. AMDUSDT perp
does trade pre-market with real depth ($11.7M in the 04:00–09:30 window on 2026-07-09), and
on that one day pre-market +2.03% was followed by +1.55% in the regular session. **One day
is not evidence.** This hypothesis is open.

## H8 — macro releases

126 releases over 2 years (CPI 38, FOMC 33, NFP 55).

| | SPY | QQQ |
|---|---|---|
| mean \|move\| in the release minute | 0.046% | 0.050% |
| mean \|move\| in the next 29 minutes | 0.152% | 0.192% |
| ratio | **3.30x** | **3.86x** |

**The move is not over in the first minute.** Being 15 seconds late costs little. But the
sign of the first minute is worthless: following it continues 48% / 50% of the time
(PF 0.15 / 0.29).

I had assumed the opposite and was wrong.

## H9 — the straddle

Bar-level, SPY / QQQ / TQQQ / SQQQ: **0/9 cells positive in every whipsaw mode.** The
arithmetic: SPY's post-release move is 0.152% against a 0.14% round-trip cost.

UVXY was the only instrument that came close, and it split on the assumption:

| whipsaw assumption | cells positive |
|---|---|
| adverse | 1/9 |
| optimistic | 6/9 |
| skip the ambiguous events | **9/9** (+15.05%, PF 1.53) |

So the whole answer lived in the 31 releases whose entry bar touched both triggers.

**Resolved with tick prints** (Alpaca free, nanosecond): on those ambiguous events the first
cross was **UP 16, DOWN 15** — a coin flip, as it had to be. Tick-resolved grid:
**0/9 cells positive at both buffers** (best −12.66%, PF 0.69). Even the *unambiguous* subset
loses (−3.98%, n=71).

The +15.05% was an artifact of entering at the trigger inside a bar and then taking profit
from that same bar's favourable extreme.

---

## The mistakes I made, in order

1. **Diagnosed the wrong cost.** Spent effort on Claude Code session costs when the money
   was going to the live interpreter's paid API calls.
2. **Used spot fees (0.20% RT) on a futures strategy.** Corrected to 0.10%. The user caught
   this. It changed signs on several cells.
3. **Impact coefficient off by 100x** in the first capacity model (`IMPACT = 5.0` meant 500bps
   of slippage at 1% participation). Every cell came out negative — because of the model, not
   the data. Caught it because the result was too uniform to be real.
4. **Entered at `price_at_signal`** (the price *at* the news instant, i.e. before the market
   moved) in the live exit engine. Not a fillable price. Shifted entries up to 0.46% on
   illiquid names, flipping trades between TP and SL: 9 TP/11 SL became 6 TP/14 SL, and
   +8.03% became +2.49%.
5. **Rigged my own straddle test.** Assumed the losing side on every ambiguous bar and called
   it "conservative". At a 0.05% buffer nearly every release is ambiguous, so every trade was
   a forced loser. The conclusion was written by the assumption.
6. **Reverse lookahead, twice.** Let a bar that began before the entry fire the stop —
   once in the strategy exit engine, once in the tick straddle.
7. **Celebrated a ratio and ignored the magnitude.** "The move after the first minute is
   3.3x larger" is true and useless: 3.3 × 0.046% is still 0.15%, below the cost. Exactly the
   error I had been criticising in the +8.03% figure.

Errors 3, 5, 6 and 7 each would have produced a *publishable* wrong answer.

---

## What I would tell the replicating agent, after they have their own numbers

The two results I have most confidence in, because two independent paths agreed:
- the exploit strategy's +8.03% in percent, and
- its collapse to ~\$33 once sized against the tape.

The result I am least confident in: **H5's downgrade grid** (15/16 cells, monotone in both
axes, n=58). It has the shape of a real effect and it has never been validated on the venue
it would trade on. If any of this deserves another look, it is that.

The result I most want checked: **H9's tick resolution.** It reverses a +15% into a −22%,
and it hangs on my handling of the entry timestamp. If I got that wrong, the straddle may be
alive.
