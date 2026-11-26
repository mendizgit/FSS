# Strategy 4: VWAP / EMA11 / ADX (spec STRATEGY_VWAP_EMA_ADX.md v1)

Re-run of the 2026-11-13 test. Data: archive 5m/15m, 2026-08-02 16:30 to 2026-11-05 09:45 UTC, 75 fee-free symbols today (denylist applied; survivorship caveat: the fee-free list is today's). 300 USDT, risk 1 %, loss cap 4 %, first win stops the day, one position. Fees are 0 on these contracts. IS = first 70 % (to 2026-10-07 23:46). Previous result (2026-11-13, 53 symbols, 94 days): spec -86.8, PF 0.80; ADX off -50.3, PF 0.92; 3 bps slippage PF 0.5-0.6.

## Account simulation (portfolio rules incl. first-win stop)

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| ADX 20/20 · slip 0 | 536 | 14% | -100.09 | 0.76 | -0.07 | 0.00 | 130.4 |
| ADX 20/20 · slip 1 tick | 477 | 13% | -181.62 | 0.51 | -0.18 | 0.00 | 194.7 |
| ADX 20/20 · slip 3 bps | 465 | 13% | -187.53 | 0.52 | -0.20 | 0.00 | 195.2 |
| ADX off · slip 0 | 529 | 14% | +139.88 | 1.19 | +0.09 | 0.00 | 149.2 |
| ADX off · slip 1 tick | 480 | 13% | -95.91 | 0.85 | -0.06 | 0.00 | 170.2 |
| ADX off · slip 3 bps | 469 | 13% | -135.52 | 0.78 | -0.11 | 0.00 | 197.4 |

## In-sample vs out-of-sample

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| ADX 20/20 · slip 0 [IS] | 422 | 11% | -113.88 | 0.67 | -0.10 | 0.00 | 130.4 |
| ADX 20/20 · slip 0 [OOS] | 114 | 23% | +13.78 | 1.20 | +0.07 | 0.00 | 23.5 |
| ADX 20/20 · slip 1 tick [IS] | 371 | 11% | -172.06 | 0.46 | -0.22 | 0.00 | 177.8 |
| ADX 20/20 · slip 1 tick [OOS] | 106 | 22% | -9.56 | 0.82 | -0.06 | 0.00 | 22.6 |
| ADX 20/20 · slip 3 bps [IS] | 343 | 12% | -173.74 | 0.47 | -0.24 | 0.00 | 174.4 |
| ADX 20/20 · slip 3 bps [OOS] | 122 | 17% | -13.79 | 0.79 | -0.08 | 0.00 | 22.6 |
| ADX off · slip 0 [IS] | 377 | 14% | +114.92 | 1.21 | +0.10 | 0.00 | 114.1 |
| ADX off · slip 0 [OOS] | 152 | 16% | +24.96 | 1.14 | +0.05 | 0.00 | 44.2 |
| ADX off · slip 1 tick [IS] | 338 | 13% | -42.72 | 0.91 | -0.03 | 0.00 | 104.2 |
| ADX off · slip 1 tick [OOS] | 142 | 14% | -53.19 | 0.63 | -0.15 | 0.00 | 69.4 |
| ADX off · slip 3 bps [IS] | 330 | 13% | -50.40 | 0.90 | -0.03 | 0.00 | 113.9 |
| ADX off · slip 3 bps [OOS] | 139 | 12% | -85.12 | 0.39 | -0.29 | 0.00 | 87.9 |

## Per-trade R (every signal counted, no account limits)

| Config | Signals | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|
| ADX 20/20 · slip 0 | 53803 | 14% | 0.96 | -0.014 | -742.0 |
| ADX 20/20 · slip 1 tick | 53803 | 13% | 0.67 | -0.149 | -8027.1 |
| ADX 20/20 · slip 3 bps | 53803 | 13% | 0.63 | -0.176 | -9477.7 |
| ADX off · slip 0 | 176355 | 15% | 0.97 | -0.010 | -1771.0 |
| ADX off · slip 1 tick | 176393 | 14% | 0.66 | -0.159 | -28128.9 |
| ADX off · slip 3 bps | 176363 | 14% | 0.62 | -0.189 | -33365.0 |

Baseline (ADX 20/20, 1 tick) exit mix, account skips {'CONCURRENCY': 1627, 'LEVERAGE': 5, 'FIRST_WIN': 34361, 'LOSS_CAP': 17329, 'MIN_SIZE': 4}:

| Exit | Trades | Net USDT |
|---|---|---|
| BE | 183 | -30.99 |
| SIGNAL | 171 | +79.14 |
| SL | 123 | -229.77 |

Monte Carlo (baseline R, 1000 reshuffles): {'dd95': 67.96465093432091, 'ruin': 100.0, 'end_median': 0.400001995628429}

## Verdict

Result: **no edge; confirms the 2026-11-13 test.**
- The spec as written (ADX 20/20, 1 tick slippage) loses **-181.6 USDT, PF 0.51** over 477 account trades (win 13 %); in-sample PF 0.46, out-of-sample PF 0.82 (106 trades, -9.6). With 3 bps slippage PF 0.52. Previous run (53 symbols, 94 days) gave -86.8 / PF 0.80 with no slippage-sensitive variant at 1 tick.
- Costs are the whole story: with zero slippage the same ADX-off signals are +139.9 (PF 1.19, OOS PF 1.14), but one tick (or 3 bps) per fill turns it into -95.9 (PF 0.85) and OOS PF 0.63. Per-trade R without account limits: PF 0.96-0.97 at zero slippage, 0.62-0.67 with slippage. The gross edge is about zero; 5m EMA-cross entries with a 1-ATR stop do not survive any realistic fill cost.
- ADX filter does not help (ADX off is better at every slippage level), the first-win rule skips 34k signals and the loss cap 17k, so the account result depends on a small number of trades.
- Exit mix (baseline): SL -229.8 (123), BE -31.0 (183), signal exit +79.1 (171).
- Win rate 13 % with a 0.5R break-even rule means most trades end at BE or a small loss; the 1 ATR stop is hit often.
**Verdict: no edge. Not worth re-testing unless the entry timing or the stop size changes.**
