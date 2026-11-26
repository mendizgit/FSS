# S8: ADX / DI gates on MACD paper (specs_alt fee snapshot)

76 symbols, live engine + today's paper parameters, each period starts flat at 300 USDT. 'Removed' = current-rules trades missing from the variant; 'Added' = new ones.

## PRE: 2026-10-24 16:42 UTC to 2026-11-22 23:30 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added |
|---|---|---|---|---|---|---|---|---|---|
| Current rules | 513 | 29% | -132.12 | 0.81 | -158.13 | 168.3 | 0 | 0 (+0.0) | 0 |
| Session-open filter 60m | 460 | 30% | -56.70 | 0.92 | -86.84 | 112.5 | 78 | 18 (+37.9) | 25 |
| Only ADX>=36 | 246 | 29% | -76.42 | 0.80 | -100.30 | 102.1 | 303 | 84 (+309.4) | 36 |
| Only ADX>=36 with DI (long +DI>-DI, short mirrored) | 142 | 32% | -3.90 | 0.99 | -38.67 | 67.4 | 424 | 115 (+386.3) | 53 |
| Only ADX>=36 against DI | 173 | 27% | -113.38 | 0.46 | -125.30 | 134.8 | 397 | 118 (+496.0) | 57 |
| Skip only if ADX>=36 and DI against the trade | 440 | 30% | -94.35 | 0.88 | -125.29 | 142.9 | 131 | 34 (+78.5) | 58 |
| Skip only if ADX>=36 and DI with the trade | 463 | 27% | -170.90 | 0.69 | -205.56 | 208.1 | 108 | 36 (+186.6) | 58 |

## LIVE: 2026-11-22 23:30 UTC to 2026-11-26 04:00 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added |
|---|---|---|---|---|---|---|---|---|---|
| Current rules | 99 | 34% | +59.51 | 1.34 | +9.10 | 73.2 | 0 | 0 (+0.0) | 0 |
| Session-open filter 60m | 88 | 36% | +104.25 | 1.64 | +53.84 | 75.0 | 12 | 3 (+4.0) | 1 |
| Only ADX>=36 | 46 | 41% | +75.41 | 2.05 | +46.19 | 26.8 | 64 | 21 (+123.3) | 11 |
| Only ADX>=36 with DI (long +DI>-DI, short mirrored) | 25 | 28% | -29.47 | 0.35 | -33.22 | 31.5 | 87 | 32 (+228.2) | 13 |
| Only ADX>=36 against DI | 36 | 47% | +98.92 | 3.27 | +68.92 | 19.6 | 76 | 23 (+127.8) | 13 |
| Skip only if ADX>=36 and DI against the trade | 89 | 31% | -24.01 | 0.85 | -74.42 | 83.7 | 25 | 11 (+104.9) | 15 |
| Skip only if ADX>=36 and DI with the trade | 92 | 37% | +83.23 | 1.55 | +32.82 | 66.2 | 16 | 2 (+4.5) | 9 |
