# Follow-Up Measurements

Run after the sealed comparison. These target the remaining work listed in
`COMPARISON.md`.

## H2 - Intended Exploit Slice

Source logs:

- `followup-h2-exploit-robustness.log`
- `followup-h2-exploit-capacity.log`

The intended exploit strategy reproduced the sealed result exactly:

- 43 strategy trades, TP 1.2%, SL 0.5%, 60m hold, 10 bps futures fee.
- In-sample headline result: +8.03%, win 60%, PF 2.07.
- Walk-forward: fit first half to TP 0.8% / SL 1.2%, then trade second half: -0.34%, PF 0.95.
- Event de-duplication: 43 trades collapse to 24 instrument-days; still +5.85%, PF 2.90.
- Cost sweep: raw trades cross below zero between 20 and 30 bps round trip.
- Capacity at 1% of entry-minute tape, $10k target, impact coefficient 0.05: +$33 on
  $60,908 deployed, ROI +0.05%.
- Five trades opened in zero-trade entry minutes and contributed +0.74% to the headline
  percent result.

Verdict: the percent edge is real in-sample, but not deployable as a robust strategy. The
out-of-sample result fails, and capacity reduces the economic result to noise.

## H5 - Analyst Actions on Binance-Tradable Equities

Source logs:

- `followup-h5-binance-equity.log`
- `followup-h5-perp-venue.log`

The two-year SIP/cash-tape run over Binance equity-perp tickers reproduced the suspicious
downgrade shape:

- Binance equity perps detected: 112 tickers.
- Two-year symbol-filtered archive: 90,234 Benzinga headlines.
- Directional candidates: 147 downgrades, 452 upgrades.
- Downgrade intraday baseline: n=60, -3.76%, PF 0.51.
- Downgrade intraday TP/SL grid: 15/16 cells net-positive, median cell +5.44%.
- Downgrade overnight grid: 0/16 cells positive.
- Upgrade intraday grid: 5/16 cells positive; upgrade overnight: 0/16.

The actual Binance-perp venue validation is still too small:

- One-year archive: 48,296 headlines.
- Downgrades: 6 tradable after perp listing, 55 dropped because the perp was not listed.
- Upgrades: 37 tradable after perp listing, 199 dropped.
- Downgrade perp-book grid looked positive, but only n=3 intraday and n=3 overnight.
- Upgrade intraday perp-book grid was 16/16 positive with n=19; overnight was mixed.

Verdict: H5 is still undecidable on the venue. The cash-tape downgrade grid has a real
shape, but the Binance-perp history is too short to validate it. The new perp-book run
also raises a new watch item: upgrade intraday perps were positive in a tiny n=19 sample,
but this is not enough to claim an edge.

## H7 - Early Pre-Market Continuation

Source log:

- `followup-h7-premarket.log`

One-year cash-tape proxy run:

- 4,447 symbol-sessions across 18 names.
- Correlation between 04:00-07:00 ET move and 07:00-close move: +0.054.
- For |early| >= 0.5%, n=1,490, continuation 53%, mean signed rest +0.286%.
- For |early| >= 1.0%, n=549, continuation 54%, mean signed rest +0.363%.
- For |early| >= 2.0%, n=121, continuation 51%, mean signed rest +0.907%.

The TP/SL trading rule failed despite the mild continuation tendency:

- 0/4 grid cells positive at all three thresholds.
- Fixed per-symbol rule at |early| >= 1.0%, TP 3%, SL 1.5%: 0/18 symbols net-positive.

Verdict: refuted for this TP/SL implementation. There is weak continuation in the raw
cash-tape proxy, but the trade construction loses across symbols after costs and exits.
The cash/perp proxy still remains a separate execution-quality question.

## H9 - UVXY Tick-Resolved Macro Straddle

Source log:

- `followup-h9-uvxy.log`

Tick-resolution reproduced the sealed result:

- 126 releases scanned; 119 had usable UVXY tick data.
- Buffer 0.15%: 88 unambiguous, 31 ambiguous one-minute bars.
- Ambiguous first-cross split at 0.15%: up 16, down 15.
- Buffer 0.15% grid: 0/9 cells positive.
- Buffer 0.30%: 105 unambiguous, 14 ambiguous.
- Buffer 0.30% grid: 0/9 cells positive.
- Best shown cell at 0.30% buffer was still negative: TP 2.0%, SL 0.5%, -12.66%, PF 0.69.

Verdict: refuted. The positive bar-level UVXY result was an ambiguity/entry-bar artifact;
tick prints remove the assumption and the grid loses.

## Bottom Line

- H2 exploit: no deployable edge after walk-forward and capacity.
- H5 analyst actions: promising-looking cash-tape downgrade grid remains unvalidated on
  Binance perps; current perp samples are too small.
- H7 pre-market continuation: refuted for the tested rule.
- H9 UVXY straddle: refuted with tick data.
