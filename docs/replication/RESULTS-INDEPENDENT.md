# Independent Blind Results

Run at 2026-07-09T20:19:14.539013Z.

Modelling choices made before opening the sealed results: crypto headline entries use the first Binance 1-minute bar at or after the news timestamp; TP/SL exits ignore the entry bar and begin with the next full bar; both TP and SL in one bar are scored worst-case; crypto futures cost is 10 bps round trip; US equity examples use 8 bps round trip as a stand-in for fees plus minimal slippage; event deduplication for H2 is first instrument-day.

## H1 - Interpreter direction edge by event_type

### depeg

| threshold | horizon | n | mean net | median net | win rate |
|---:|---|---:|---:|---:|---:|
| 0.0 | 5m | 3 | -0.090% | -0.100% | 0.0% |
| 0.0 | 15m | 3 | -0.103% | -0.101% | 33.3% |
| 0.0 | 1h | 3 | -0.134% | -0.098% | 33.3% |
| 0.0 | 4h | 3 | -0.167% | -0.105% | 33.3% |
| 0.5 | 5m | 2 | -0.083% | -0.083% | 0.0% |
| 0.5 | 15m | 2 | -0.104% | -0.104% | 50.0% |
| 0.5 | 1h | 2 | -0.152% | -0.152% | 50.0% |
| 0.5 | 4h | 2 | -0.198% | -0.198% | 50.0% |
| 0.6 | 5m | 2 | -0.083% | -0.083% | 0.0% |
| 0.6 | 15m | 2 | -0.104% | -0.104% | 50.0% |
| 0.6 | 1h | 2 | -0.152% | -0.152% | 50.0% |
| 0.6 | 4h | 2 | -0.198% | -0.198% | 50.0% |

### exploit

| threshold | horizon | n | mean net | median net | win rate |
|---:|---|---:|---:|---:|---:|
| 0.0 | 5m | 66 | -0.029% | -0.069% | 36.4% |
| 0.0 | 15m | 66 | -0.090% | -0.080% | 43.9% |
| 0.0 | 1h | 66 | -0.104% | -0.060% | 47.0% |
| 0.0 | 4h | 66 | -0.305% | -0.357% | 42.4% |
| 0.5 | 5m | 53 | 0.005% | -0.049% | 37.7% |
| 0.5 | 15m | 53 | -0.103% | -0.077% | 43.4% |
| 0.5 | 1h | 53 | -0.092% | -0.013% | 49.1% |
| 0.5 | 4h | 53 | -0.265% | -0.345% | 43.4% |
| 0.6 | 5m | 43 | 0.039% | -0.022% | 44.2% |
| 0.6 | 15m | 43 | -0.101% | -0.058% | 46.5% |
| 0.6 | 1h | 43 | -0.065% | 0.037% | 55.8% |
| 0.6 | 4h | 43 | -0.140% | -0.053% | 46.5% |
| 0.7 | 5m | 17 | 0.141% | -0.014% | 41.2% |
| 0.7 | 15m | 17 | -0.116% | -0.100% | 35.3% |
| 0.7 | 1h | 17 | -0.238% | 0.013% | 52.9% |
| 0.7 | 4h | 17 | -0.947% | -0.773% | 23.5% |
| 0.8 | 5m | 3 | -0.270% | -0.014% | 33.3% |
| 0.8 | 15m | 3 | -0.298% | -0.100% | 33.3% |
| 0.8 | 1h | 3 | -0.090% | 0.145% | 66.7% |
| 0.8 | 4h | 3 | -0.246% | -0.345% | 33.3% |

### listing

| threshold | horizon | n | mean net | median net | win rate |
|---:|---|---:|---:|---:|---:|
| 0.0 | 5m | 345 | -0.132% | -0.100% | 31.6% |
| 0.0 | 15m | 345 | -0.165% | -0.100% | 35.1% |
| 0.0 | 1h | 344 | -0.028% | -0.054% | 47.4% |
| 0.0 | 4h | 343 | 0.090% | -0.050% | 47.2% |
| 0.5 | 5m | 285 | -0.153% | -0.100% | 30.2% |
| 0.5 | 15m | 285 | -0.185% | -0.100% | 34.4% |
| 0.5 | 1h | 284 | -0.052% | -0.091% | 46.5% |
| 0.5 | 4h | 283 | 0.044% | -0.080% | 46.6% |
| 0.6 | 5m | 189 | -0.171% | -0.100% | 27.0% |
| 0.6 | 15m | 189 | -0.228% | -0.115% | 33.3% |
| 0.6 | 1h | 188 | -0.132% | -0.096% | 45.2% |
| 0.6 | 4h | 187 | 0.008% | -0.080% | 44.9% |
| 0.7 | 5m | 26 | -0.178% | -0.237% | 26.9% |
| 0.7 | 15m | 26 | -0.541% | -0.347% | 23.1% |
| 0.7 | 1h | 26 | 0.380% | -0.139% | 42.3% |
| 0.7 | 4h | 26 | 0.732% | 0.674% | 57.7% |
| 0.8 | 5m | 2 | 6.194% | 6.194% | 100.0% |
| 0.8 | 15m | 2 | 4.423% | 4.423% | 100.0% |
| 0.8 | 1h | 2 | 7.367% | 7.367% | 100.0% |
| 0.8 | 4h | 2 | 7.117% | 7.117% | 50.0% |

### macro_regime

| threshold | horizon | n | mean net | median net | win rate |
|---:|---|---:|---:|---:|---:|
| 0.0 | 5m | 627 | -0.103% | -0.100% | 21.7% |
| 0.0 | 15m | 627 | -0.109% | -0.100% | 32.2% |
| 0.0 | 1h | 624 | -0.096% | -0.087% | 40.5% |
| 0.0 | 4h | 623 | -0.040% | -0.063% | 46.9% |
| 0.5 | 5m | 563 | -0.100% | -0.100% | 22.2% |
| 0.5 | 15m | 563 | -0.106% | -0.089% | 32.3% |
| 0.5 | 1h | 561 | -0.088% | -0.081% | 41.0% |
| 0.5 | 4h | 560 | -0.012% | -0.040% | 48.2% |
| 0.6 | 5m | 429 | -0.099% | -0.100% | 24.7% |
| 0.6 | 15m | 429 | -0.109% | -0.087% | 34.3% |
| 0.6 | 1h | 427 | -0.073% | -0.080% | 41.5% |
| 0.6 | 4h | 426 | 0.014% | 0.019% | 50.2% |
| 0.7 | 5m | 94 | -0.092% | -0.099% | 27.7% |
| 0.7 | 15m | 94 | -0.115% | -0.096% | 41.5% |
| 0.7 | 1h | 94 | -0.164% | -0.245% | 36.2% |
| 0.7 | 4h | 94 | -0.083% | -0.116% | 42.6% |
| 0.8 | 5m | 3 | -0.205% | -0.105% | 0.0% |
| 0.8 | 15m | 3 | -0.061% | -0.047% | 33.3% |
| 0.8 | 1h | 3 | -0.163% | -0.080% | 0.0% |
| 0.8 | 4h | 3 | -0.397% | -0.367% | 0.0% |

### other

| threshold | horizon | n | mean net | median net | win rate |
|---:|---|---:|---:|---:|---:|
| 0.0 | 5m | 738 | -0.101% | -0.100% | 28.3% |
| 0.0 | 15m | 738 | -0.076% | -0.100% | 35.6% |
| 0.0 | 1h | 734 | -0.105% | -0.100% | 43.1% |
| 0.0 | 4h | 731 | 0.106% | -0.005% | 49.7% |
| 0.5 | 5m | 466 | -0.105% | -0.100% | 29.2% |
| 0.5 | 15m | 466 | -0.089% | -0.100% | 38.6% |
| 0.5 | 1h | 466 | -0.127% | -0.088% | 45.7% |
| 0.5 | 4h | 465 | 0.117% | -0.009% | 49.7% |
| 0.6 | 5m | 287 | -0.110% | -0.100% | 28.2% |
| 0.6 | 15m | 287 | -0.095% | -0.100% | 38.0% |
| 0.6 | 1h | 287 | -0.156% | -0.089% | 47.4% |
| 0.6 | 4h | 287 | 0.110% | -0.034% | 49.1% |
| 0.7 | 5m | 21 | -0.106% | -0.100% | 38.1% |
| 0.7 | 15m | 21 | -0.050% | -0.100% | 38.1% |
| 0.7 | 1h | 21 | -0.252% | -0.273% | 42.9% |
| 0.7 | 4h | 21 | 0.064% | 0.107% | 57.1% |
| 0.8 | 5m | 1 | -0.100% | -0.100% | 0.0% |
| 0.8 | 15m | 1 | -0.100% | -0.100% | 0.0% |
| 0.8 | 1h | 1 | 0.313% | 0.313% | 100.0% |
| 0.8 | 4h | 1 | 0.107% | 0.107% | 100.0% |

### regulation

| threshold | horizon | n | mean net | median net | win rate |
|---:|---|---:|---:|---:|---:|
| 0.0 | 5m | 483 | -0.105% | -0.101% | 19.9% |
| 0.0 | 15m | 482 | -0.112% | -0.095% | 28.4% |
| 0.0 | 1h | 481 | -0.077% | -0.116% | 39.7% |
| 0.0 | 4h | 475 | -0.049% | -0.117% | 44.0% |
| 0.5 | 5m | 378 | -0.110% | -0.102% | 21.4% |
| 0.5 | 15m | 378 | -0.115% | -0.100% | 28.0% |
| 0.5 | 1h | 378 | -0.049% | -0.110% | 40.7% |
| 0.5 | 4h | 376 | -0.008% | -0.097% | 46.0% |
| 0.6 | 5m | 254 | -0.111% | -0.100% | 20.5% |
| 0.6 | 15m | 254 | -0.146% | -0.102% | 25.6% |
| 0.6 | 1h | 254 | -0.109% | -0.125% | 36.6% |
| 0.6 | 4h | 252 | -0.128% | -0.247% | 40.5% |
| 0.7 | 5m | 52 | -0.119% | -0.098% | 23.1% |
| 0.7 | 15m | 52 | -0.153% | -0.116% | 25.0% |
| 0.7 | 1h | 52 | -0.176% | -0.152% | 40.4% |
| 0.7 | 4h | 52 | -0.417% | -0.533% | 36.5% |
| 0.8 | 5m | 1 | 0.604% | 0.604% | 100.0% |
| 0.8 | 15m | 1 | -0.100% | -0.100% | 0.0% |
| 0.8 | 1h | 1 | -2.213% | -2.213% | 0.0% |
| 0.8 | 4h | 1 | -2.213% | -2.213% | 0.0% |

Best blind H1 slice by mean net return: `listing` confidence >= 0.8, 1h, n=2, mean 7.367%.

## H2 - TP/SL exits for the H1-favoured crypto slice

Selected events with fills: 2. Baseline fixed 60-minute exit mean: 7.556%, median 7.556%.

| TP | SL | n | mean net | positive trades |
|---:|---:|---:|---:|---:|
| 0.300% | 0.300% | 2 | -0.100% | 1/2 |
| 0.300% | 0.600% | 2 | -0.250% | 1/2 |
| 0.300% | 1.000% | 2 | -0.450% | 1/2 |
| 0.300% | 1.500% | 2 | 0.200% | 2/2 |
| 0.600% | 0.300% | 2 | 0.050% | 1/2 |
| 0.600% | 0.600% | 2 | -0.100% | 1/2 |
| 0.600% | 1.000% | 2 | -0.300% | 1/2 |
| 0.600% | 1.500% | 2 | 0.500% | 2/2 |
| 1.000% | 0.300% | 2 | 0.250% | 1/2 |
| 1.000% | 0.600% | 2 | 0.100% | 1/2 |
| 1.000% | 1.000% | 2 | -0.100% | 1/2 |
| 1.000% | 1.500% | 2 | 0.900% | 2/2 |
| 1.500% | 0.300% | 2 | 0.500% | 1/2 |
| 1.500% | 0.600% | 2 | 0.350% | 1/2 |
| 1.500% | 1.000% | 2 | 0.150% | 1/2 |
| 1.500% | 1.500% | 2 | 1.400% | 2/2 |

Positive cells: 10/16. Best in-sample cell: (0.015, 0.015) = 1.400%.
Dedup rule: first event per instrument per UTC day. 2 headline trades collapse to 2 independent instrument-days; fixed-exit mean becomes 7.556%.
Capacity proxy: cap each trade at min($10,000, 1% of entry-minute quote volume). Fixed-exit total dollars: $19.48; median entry-minute quote volume $7,466.
Zero-trade entry minutes: 0.

## H3 - Trump headlines and BTC/ETH 5-minute moves

BTC/ETH headlines with 5m outcomes: 2212. Trump-related: 353.
Mean absolute post-headline 5m move: Trump 0.097%; all BTC/ETH headlines 0.118%.
Charitable late-print check: mean absolute 5m pre-headline move on fetched Trump rows 0.105%.

## H4 - Big catchable BTC/ETH moves and direction calls

- >= 1.000% within 1h: 218 events, 474.0/month; direction correct 56/218 (25.7%).
- >= 2.000% within 1h: 54 events, 117.4/month; direction correct 9/54 (16.7%).
- >= 3.000% within 1h: 25 events, 54.4/month; direction correct 5/25 (20.0%).

## H5-H9 - US equities and macro tests

Binance equity-perp symbols detected: 8. Basket used for finite API pass: AAPL, AMD, COIN, GOOGL, META, MSFT, NVDA, TSLA.
### H5 analyst actions
- upgrade: n=235, mean 60m net -0.055%, median -0.107%, win rate 44.7%. Regex excludes maintains/reiterates and credit-rating text unless it also matches the action side.
- downgrade: n=103, mean 60m net -0.056%, median -0.016%, win rate 49.5%. Regex excludes maintains/reiterates and credit-rating text unless it also matches the action side.

### H6 morning continuation
- AAPL: days=117, sign agreement=48.7%, corr=-0.078
- AMD: days=121, sign agreement=48.8%, corr=0.014
- COIN: days=113, sign agreement=59.3%, corr=-0.059
- GOOGL: days=119, sign agreement=47.9%, corr=-0.122
- META: days=117, sign agreement=51.3%, corr=-0.012
- MSFT: days=119, sign agreement=49.6%, corr=-0.029
- NVDA: days=123, sign agreement=57.7%, corr=0.087
- TSLA: days=123, sign agreement=48.8%, corr=0.027

### H7 early pre-market continuation
Used Alpaca SIP cash bars as a proxy for perp signal formation. I did not treat this as fully defensible without trade-by-trade perp/cash basis checks; this run only measures whether the cash-tape signal exists.
- AAPL: threshold 0.5%, trades=10, mean net 0.070%, win rate 40.0%.
- AMD: threshold 0.5%, trades=32, mean net -0.018%, win rate 46.9%.
- COIN: threshold 0.5%, trades=39, mean net -1.028%, win rate 33.3%.
- GOOGL: threshold 0.5%, trades=15, mean net 0.684%, win rate 66.7%.
- META: threshold 0.5%, trades=17, mean net 0.929%, win rate 64.7%.
- MSFT: threshold 0.5%, trades=15, mean net 0.984%, win rate 86.7%.

### H8/H9 macro releases
- SPY: H8 n=10, first-minute abs 0.040%, next-29 abs 0.119%, sign agreement 50.0%; H9 coarse straddle buffer 15bp/TP40bp/SL30bp worst-case-both mean -0.201%.
- QQQ: H8 n=10, first-minute abs 0.072%, next-29 abs 0.134%, sign agreement 40.0%; H9 coarse straddle buffer 15bp/TP40bp/SL30bp worst-case-both mean -0.075%.
- TQQQ: H8 n=10, first-minute abs 0.185%, next-29 abs 0.404%, sign agreement 40.0%; H9 coarse straddle buffer 15bp/TP40bp/SL30bp worst-case-both mean -0.180%.
For H9 I used worst-case resolution when a 1-minute release bar touched both triggers. Tick prints are required before claiming more than this bound.

## Open modelling choices and discarded numbers

- Confirmation-latency entry was not used for H1 headline outcome tables because `outcome` is anchored to the news instant and does not contain confirmed-entry forward returns. I treated H1 as a zero-latency upper bound.
- H5-H9 were constrained to a finite API pass over detected/representative Binance equity-perp symbols and 2026 year-to-date windows, not the full Benzinga archive back to 2015.
- H9 is reported as a coarse worst-case bar bound, not as a tick-resolved result.
