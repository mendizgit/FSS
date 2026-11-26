# S9: 3-unit-only rule (lowfee fee snapshot)

78 symbols, live engine + today's paper parameters, each period starts flat at 300 USDT. 'Removed' = current-rules trades missing from the variant; 'Added' = new ones.

## PRE: 2026-10-24 16:42 UTC to 2026-11-22 23:30 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added | Total R | Total R w/o best |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Current rules | 514 | 24% | -1.56 | 1.00 | -33.37 | 116.4 | 0 | 0 (+0.0) | 0 | +6.5 | -4.9 |
| Shadow: session-open filter 60m | 458 | 24% | +96.12 | 1.10 | +53.57 | 90.7 | 82 | 19 (+93.6) | 26 | +30.6 | +19.1 |
| 3 units only | 243 | 24% | +23.69 | 1.04 | -19.83 | 124.2 | 367 | 84 (+472.1) | 96 | +9.7 | -1.8 |
| 3 units only + session filter (extra) | 208 | 25% | +67.96 | 1.12 | +19.76 | 85.4 | 402 | 91 (+524.8) | 96 | +17.7 | +6.3 |

Current-rules trades by units:

| Units | Trades | Net | PF | Avg R | Total R w/o best |
|---|---|---|---|---|---|
| 1 | 113 | +22.81 | 1.24 | +0.13 | +3.3 |
| 2 | 248 | -86.30 | 0.80 | -0.10 | -36.3 |
| 3 | 153 | +61.93 | 1.18 | +0.12 | +9.6 |

## LIVE: 2026-11-22 23:30 UTC to 2026-11-26 13:00 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added | Total R | Total R w/o best |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Current rules | 107 | 30% | +131.87 | 1.63 | +77.02 | 56.7 | 0 | 0 (+0.0) | 0 | +19.2 | +7.0 |
| Shadow: session-open filter 60m | 96 | 32% | +184.00 | 1.92 | +129.15 | 56.2 | 12 | 2 (+4.6) | 1 | +27.8 | +15.6 |
| 3 units only | 56 | 39% | +213.29 | 2.44 | +157.58 | 37.6 | 64 | 15 (+71.8) | 13 | +40.2 | +28.1 |
| 3 units only + session filter (extra) | 50 | 42% | +234.83 | 2.80 | +178.48 | 38.6 | 70 | 16 (+71.8) | 13 | +43.3 | +31.1 |

Current-rules trades by units:

| Units | Trades | Net | PF | Avg R | Total R w/o best |
|---|---|---|---|---|---|
| 1 | 21 | -8.87 | 0.57 | -0.28 | -8.7 |
| 2 | 43 | -25.81 | 0.70 | -0.17 | -16.5 |
| 3 | 43 | +166.56 | 2.63 | +0.76 | +20.5 |
