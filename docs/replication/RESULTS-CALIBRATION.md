# Independent Calibration Results

Run at 2026-07-09T20:17:36.859742Z. Synthetic seed: 20260709.

## Known-answer test 1: random walk

- Events: 500
- Fixed 20-minute baseline mean after 10 bps round trip: -0.154%
- Positive TP/SL cells after costs: 0/16
- Best cell: (0.004, 0.002) = -0.092%; worst cell: (0.008, 0.008) = -0.165%

Interpretation: the random walk does not produce a robust edge. The few positive/less-negative cells are scattered grid noise, not a tradable claim.

## Known-answer test 2: planted directional drift

- Events: 76 non-overlapping scheduled events
- Fixed 20-minute baseline mean after 10 bps round trip: 1.438%
- Positive TP/SL cells after costs: 16/16
- Best cell: (0.008, 0.002) = 0.700%; worst cell: (0.002, 0.002) = 0.100%

Interpretation: the same harness finds a deliberately planted edge. Exits are evaluated starting with the bar after entry, so the entry bar cannot donate pre-entry high/low extremes.
