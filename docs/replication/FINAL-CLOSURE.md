# Final Closure Checks

Run at 2026-07-09T21:04:45.536017Z.

## H5 Cash-Equity Downgrade Walk-Forward

Candidates from `research/.cache_news_2yr.json`: 112 intraday downgrade headlines; usable trades: 112.
Unfitted 5-minute baseline, all usable trades: n=112, net=-5.99%, PF=0.66.
Fitted first-half cell: TP 2.0% / SL 1.2%.
Train result on fitted cell: n=56, net=+18.21%, PF=2.51.
Out-of-sample second half on fitted cell: n=56, net=+10.58%, PF=1.58.
Second-half unfitted 5-minute baseline: n=56, net=-4.29%, PF=0.52.

## H7 Cash/Perp Proxy Validation

Window: 2026-05-09 through 2026-07-08, 04:00-07:00 ET, symbols with Binance equity perps and overlapping Alpaca SIP bars.
Paired symbol-days: 476 across 12 symbols.
Cash/perp early-move correlation: 0.952.
Cash/perp sign agreement: 87.8%.
Mean absolute cash-vs-perp return difference: 0.187%.

- AMD: n=40, corr=0.963, sign agreement=80.0%
- NVDA: n=40, corr=0.852, sign agreement=90.0%
- TSLA: n=40, corr=0.918, sign agreement=87.5%
- AAPL: n=40, corr=0.774, sign agreement=80.0%
- MSFT: n=40, corr=0.978, sign agreement=97.5%
- META: n=40, corr=0.848, sign agreement=82.5%
- GOOGL: n=40, corr=0.925, sign agreement=87.5%
- AMZN: n=40, corr=0.883, sign agreement=82.5%
- INTC: n=40, corr=0.982, sign agreement=87.5%
- MU: n=40, corr=0.973, sign agreement=97.5%
- COIN: n=36, corr=0.844, sign agreement=86.1%
- PLTR: n=40, corr=0.969, sign agreement=95.0%

## H2 Historical Order-Book Depth

Historical Binance order-book snapshots for the exploit entry minutes are not available from the free endpoints used in this audit. Current order-book depth would not answer the historical capacity question. The completed capacity check therefore remains bounded by entry-minute quote volume and zero-trade-minute filters.

## H5 Future Perp History

No script can create pre-listing Binance equity-perp history. The venue-valid H5 answer remains pending more live history unless the execution venue changes to cash equities.
