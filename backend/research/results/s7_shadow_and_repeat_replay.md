# S7: session-open filter and same-coin wait rules (replay)

76 symbols, live engine + today's paper parameters, each period starts flat at 300 USDT. 'Removed' = current-rules trades missing from the variant; 'Added' = new ones.

## PRE: 2026-10-24 16:42 UTC to 2026-11-22 23:30 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added |
|---|---|---|---|---|---|---|---|---|---|
| Current rules | 513 | 29% | -132.12 | 0.81 | -158.13 | 168.3 | 0 | 0 (+0.0) | 0 |
| Session-open filter 60m | 460 | 30% | -56.70 | 0.92 | -86.84 | 112.5 | 78 | 18 (+37.9) | 25 |
| Wait 5m after SL (same coin) | 480 | 28% | -164.47 | 0.73 | -190.54 | 192.1 | 74 | 21 (+95.0) | 41 |
| Wait 5m after SL or BE | 478 | 28% | -179.68 | 0.69 | -205.11 | 206.9 | 86 | 27 (+123.7) | 51 |
| Wait 15m after SL | 470 | 28% | -135.85 | 0.79 | -162.86 | 179.6 | 89 | 28 (+93.7) | 46 |
| Wait 15m after SL or BE | 460 | 28% | -142.57 | 0.77 | -169.06 | 186.0 | 107 | 34 (+123.6) | 54 |
| Wait 30m after SL or BE | 445 | 28% | -150.16 | 0.73 | -177.28 | 195.4 | 126 | 39 (+161.7) | 58 |

## LIVE: 2026-11-22 23:30 UTC to 2026-11-26 04:00 UTC

| Variant | Trades | Win | Net | PF | Net w/o best | Max DD | Removed | Winners removed (USDT) | Added |
|---|---|---|---|---|---|---|---|---|---|
| Current rules | 99 | 34% | +59.51 | 1.34 | +9.10 | 73.2 | 0 | 0 (+0.0) | 0 |
| Session-open filter 60m | 88 | 36% | +104.25 | 1.64 | +53.84 | 75.0 | 12 | 3 (+4.0) | 1 |
| Wait 5m after SL (same coin) | 96 | 35% | +72.67 | 1.44 | +22.26 | 64.2 | 12 | 4 (+3.8) | 9 |
| Wait 5m after SL or BE | 93 | 37% | +84.52 | 1.55 | +34.12 | 59.1 | 15 | 4 (+3.8) | 9 |
| Wait 15m after SL | 90 | 33% | +45.46 | 1.28 | -4.95 | 64.6 | 16 | 8 (+55.4) | 7 |
| Wait 15m after SL or BE | 86 | 34% | +61.99 | 1.43 | +11.58 | 56.4 | 20 | 9 (+55.4) | 7 |
| Wait 30m after SL or BE | 80 | 34% | +46.48 | 1.35 | -3.93 | 45.7 | 26 | 11 (+80.6) | 7 |
