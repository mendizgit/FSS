# S8: ADX / DI gates on MACD paper (specs fee snapshot)

76 symbols, live engine + today's paper parameters, each period starts flat at 300 USDT. 'Removed' = current-rules trades missing from the variant; 'Added' = new ones.

## PRE: 2026-10-24 16:42 UTC to 2026-11-22 23:30 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added |
|---|---|---|---|---|---|---|---|---|---|
| Current rules | 513 | 24% | -5.69 | 0.99 | -37.49 | 120.8 | 0 | 0 (+0.0) | 0 |
| Session-open filter 60m | 457 | 24% | +88.33 | 1.10 | +46.40 | 88.6 | 82 | 19 (+92.7) | 26 |
| Only ADX>=36 | 244 | 25% | -46.92 | 0.88 | -74.21 | 94.8 | 306 | 71 (+509.2) | 37 |
| Only ADX>=36 with DI (long +DI>-DI, short mirrored) | 145 | 27% | +2.00 | 1.01 | -36.97 | 60.8 | 426 | 93 (+627.5) | 58 |
| Only ADX>=36 against DI | 172 | 19% | -107.45 | 0.49 | -119.40 | 136.1 | 398 | 103 (+759.8) | 57 |
| Skip only if ADX>=36 and DI against the trade | 442 | 25% | +68.21 | 1.07 | +21.35 | 126.7 | 131 | 24 (+120.2) | 60 |
| Skip only if ADX>=36 and DI with the trade | 469 | 22% | -85.02 | 0.87 | -120.42 | 184.5 | 103 | 32 (+250.6) | 59 |

## LIVE: 2026-11-22 23:30 UTC to 2026-11-26 04:00 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added |
|---|---|---|---|---|---|---|---|---|---|
| Current rules | 100 | 31% | +126.50 | 1.68 | +71.65 | 56.7 | 0 | 0 (+0.0) | 0 |
| Session-open filter 60m | 89 | 34% | +178.28 | 2.01 | +123.43 | 56.2 | 12 | 2 (+4.6) | 1 |
| Only ADX>=36 | 48 | 35% | +94.30 | 2.20 | +57.17 | 27.7 | 63 | 19 (+179.7) | 11 |
| Only ADX>=36 with DI (long +DI>-DI, short mirrored) | 26 | 31% | -23.31 | 0.50 | -28.02 | 26.3 | 87 | 28 (+302.7) | 13 |
| Only ADX>=36 against DI | 36 | 39% | +118.71 | 3.69 | +81.58 | 20.4 | 77 | 22 (+190.5) | 13 |
| Skip only if ADX>=36 and DI against the trade | 88 | 31% | +32.18 | 1.19 | -22.67 | 51.5 | 26 | 9 (+123.0) | 14 |
| Skip only if ADX>=36 and DI with the trade | 92 | 34% | +165.17 | 2.01 | +110.32 | 53.3 | 18 | 3 (+10.8) | 10 |
