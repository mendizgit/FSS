# S9: 3-unit-only rule (highfee fee snapshot)

78 symbols, live engine + today's paper parameters, each period starts flat at 300 USDT. 'Removed' = current-rules trades missing from the variant; 'Added' = new ones.

## PRE: 2026-10-24 16:42 UTC to 2026-11-22 23:30 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added | Total R | Total R w/o best |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Current rules | 515 | 29% | -132.58 | 0.81 | -158.60 | 168.7 | 0 | 0 (+0.0) | 0 | -49.0 | -60.5 |
| Shadow: session-open filter 60m | 462 | 30% | -55.96 | 0.93 | -86.22 | 113.1 | 78 | 18 (+37.8) | 25 | -16.4 | -28.0 |
| 3 units only | 244 | 30% | -66.33 | 0.87 | -100.25 | 126.3 | 364 | 99 (+309.9) | 93 | -12.8 | -21.3 |
| 3 units only + session filter (extra) | 210 | 32% | -15.44 | 0.97 | -49.36 | 96.9 | 398 | 107 (+328.1) | 93 | -0.3 | -8.8 |

Current-rules trades by units:

| Units | Trades | Net | PF | Avg R | Total R w/o best |
|---|---|---|---|---|---|
| 1 | 111 | +1.89 | 1.02 | +0.03 | -8.0 |
| 2 | 248 | -121.51 | 0.66 | -0.21 | -63.2 |
| 3 | 156 | -12.97 | 0.95 | +0.00 | -6.8 |

## LIVE: 2026-11-22 23:30 UTC to 2026-11-26 13:00 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added | Total R | Total R w/o best |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Current rules | 106 | 34% | +62.59 | 1.33 | +12.18 | 73.2 | 0 | 0 (+0.0) | 0 | +6.6 | -4.6 |
| Shadow: session-open filter 60m | 95 | 36% | +107.30 | 1.58 | +56.89 | 75.0 | 12 | 3 (+4.0) | 1 | +15.3 | +4.1 |
| 3 units only | 55 | 49% | +143.77 | 2.08 | +93.36 | 33.3 | 64 | 15 (+60.1) | 13 | +29.2 | +18.0 |
| 3 units only + session filter (extra) | 49 | 51% | +161.60 | 2.39 | +111.19 | 34.3 | 70 | 17 (+60.1) | 13 | +32.1 | +20.9 |

Current-rules trades by units:

| Units | Trades | Net | PF | Avg R | Total R w/o best |
|---|---|---|---|---|---|
| 1 | 21 | -9.83 | 0.51 | -0.29 | -8.6 |
| 2 | 43 | -31.16 | 0.62 | -0.21 | -17.6 |
| 3 | 42 | +103.58 | 2.14 | +0.52 | +10.6 |
