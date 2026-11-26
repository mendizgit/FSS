# Strategy 3: Session Range Sweep (spec STRATEGY_SESSION_RANGE_SWEEP.md v1.1)

## Run A: exec 5m, Aug 2 - Nov 5 (larger sample)

Period 2026-08-02 16:30 to 2026-11-05 09:40 UTC, 158 symbols, IS = first 70 % (to 2026-10-07 23:43). Account: 300 USDT, risk 1 %, loss cap 3 %, one position, 1 tick stop slippage. Baseline = entry 0.5, SL beyond sweep wick, gate pool (92 setups passed the filters; skips {'CONCURRENCY': 2, 'MIN_SIZE': 1}).

### Account simulation, all variants

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| entry 0.5 · SL range · pool gate | 19 | 32% | +2.05 | 1.07 | +0.04 | 0.11 | 15.3 |
| entry 0.5 · SL sweep · pool gate | 15 | 33% | +0.45 | 1.02 | +0.02 | 0.06 | 12.1 |
| entry 0.618 · SL range · pool gate | 16 | 31% | -9.80 | 0.69 | -0.20 | 0.12 | 20.9 |
| entry 0.618 · SL sweep · pool gate | 10 | 40% | +3.16 | 1.28 | +0.11 | 0.06 | 6.0 |
| entry 0.75 · SL range · pool gate | 10 | 20% | -7.37 | 0.56 | -0.24 | 0.06 | 8.7 |
| entry 0.75 · SL sweep · pool gate | 5 | 80% | +13.07 | inf | +0.86 | 0.02 | 0.0 |
| entry 0.5 · SL range · pool rank | 50 | 30% | -15.19 | 0.80 | -0.10 | 0.33 | 23.7 |
| entry 0.5 · SL sweep · pool rank | 38 | 37% | -3.60 | 0.93 | -0.03 | 0.19 | 18.5 |
| entry 0.618 · SL range · pool rank | 40 | 38% | -17.54 | 0.73 | -0.15 | 0.36 | 22.7 |
| entry 0.618 · SL sweep · pool rank | 26 | 31% | -19.02 | 0.53 | -0.25 | 0.27 | 19.0 |
| entry 0.75 · SL range · pool rank | 25 | 32% | -14.02 | 0.63 | -0.19 | 0.29 | 14.1 |
| entry 0.75 · SL sweep · pool rank | 20 | 45% | -0.90 | 0.97 | -0.01 | 0.17 | 11.1 |
| entry 0.5 · SL range · pool none | 121 | 36% | -42.42 | 0.78 | -0.12 | 2.93 | 50.4 |
| entry 0.5 · SL sweep · pool none | 85 | 39% | -30.79 | 0.77 | -0.12 | 1.40 | 46.7 |
| entry 0.618 · SL range · pool none | 95 | 42% | -20.18 | 0.86 | -0.07 | 2.50 | 32.0 |
| entry 0.618 · SL sweep · pool none | 70 | 44% | -13.55 | 0.87 | -0.06 | 1.58 | 20.1 |
| entry 0.75 · SL range · pool none | 65 | 48% | +6.84 | 1.07 | +0.04 | 1.33 | 22.4 |
| entry 0.75 · SL sweep · pool none | 46 | 43% | -12.57 | 0.82 | -0.09 | 0.82 | 18.9 |

### Setups, fill rate and per-trade R (no account limits)

| Config | Setups | Filled | Fill rate | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|---|---|
| entry 0.5 · SL range · pool gate | 105 | 24 | 23% | 29% | 1.01 | +0.004 | +0.1 |
| entry 0.5 · SL sweep · pool gate | 92 | 18 | 20% | 33% | 1.03 | +0.013 | +0.2 |
| entry 0.618 · SL range · pool gate | 94 | 24 | 26% | 29% | 0.80 | -0.107 | -2.6 |
| entry 0.618 · SL sweep · pool gate | 77 | 14 | 18% | 43% | 1.33 | +0.119 | +1.7 |
| entry 0.75 · SL range · pool gate | 78 | 15 | 19% | 20% | 0.62 | -0.178 | -2.7 |
| entry 0.75 · SL sweep · pool gate | 57 | 8 | 14% | 62% | 4.93 | +0.492 | +3.9 |
| entry 0.5 · SL range · pool rank | 246 | 85 | 35% | 32% | 0.99 | -0.006 | -0.5 |
| entry 0.5 · SL sweep · pool rank | 211 | 62 | 29% | 42% | 1.23 | +0.097 | +6.0 |
| entry 0.618 · SL range · pool rank | 214 | 72 | 34% | 39% | 0.99 | -0.006 | -0.4 |
| entry 0.618 · SL sweep · pool rank | 164 | 42 | 26% | 36% | 0.79 | -0.100 | -4.2 |
| entry 0.75 · SL range · pool rank | 156 | 44 | 28% | 30% | 0.66 | -0.166 | -7.3 |
| entry 0.75 · SL sweep · pool rank | 113 | 30 | 27% | 37% | 0.74 | -0.121 | -3.6 |
| entry 0.5 · SL range · pool none | 860 | 277 | 32% | 36% | 0.87 | -0.070 | -19.5 |
| entry 0.5 · SL sweep · pool none | 704 | 190 | 27% | 42% | 0.99 | -0.006 | -1.1 |
| entry 0.618 · SL range · pool none | 739 | 235 | 32% | 43% | 0.98 | -0.011 | -2.5 |
| entry 0.618 · SL sweep · pool none | 556 | 141 | 25% | 43% | 0.87 | -0.066 | -9.3 |
| entry 0.75 · SL range · pool none | 557 | 148 | 27% | 45% | 0.96 | -0.017 | -2.6 |
| entry 0.75 · SL sweep · pool none | 390 | 84 | 22% | 45% | 0.89 | -0.051 | -4.3 |

### Baseline detail

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| baseline full | 15 | 33% | +0.45 | 1.02 | +0.02 | 0.06 | 12.1 |
| baseline in-sample | 11 | 45% | +12.52 | 2.41 | +0.38 | 0.03 | 5.9 |
| baseline out-of-sample | 4 | 0% | -12.07 | 0.00 | -0.98 | 0.04 | 12.1 |

| Group (per-trade R) | Trades | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|
| longs | 9 | 33% | 0.80 | -0.110 | -1.0 |
| shorts | 9 | 33% | 1.40 | +0.135 | +1.2 |
| weekday 0 | 3 | 33% | 0.64 | -0.238 | -0.7 |
| weekday 1 | 4 | 50% | inf | +0.771 | +3.1 |
| weekday 2 | 2 | 50% | inf | +0.004 | +0.0 |
| weekday 4 | 5 | 20% | 0.91 | -0.055 | -0.3 |
| weekday 5 | 3 | 33% | 0.57 | -0.290 | -0.9 |
| weekday 6 | 1 | 0% | 0.00 | -1.006 | -1.0 |
| fee-free symbols | 13 | 23% | 0.97 | -0.015 | -0.2 |
| fee-paying symbols | 5 | 60% | 1.21 | +0.086 | +0.4 |

| Exit | Trades | Net USDT |
|---|---|---|
| BE | 4 | +0.03 |
| SL | 7 | -20.96 |
| TIME | 1 | +5.92 |
| TP1 | 3 | +15.46 |

Monte Carlo (baseline R, 1000 reshuffles): {'dd95': 5.745453863448602, 'ruin': 0.0, 'end_median': 1.0014061541644084}

## Run B: exec 1m, Oct 23 - Nov 25 (spec resolution)

Period 2026-10-23 16:42 to 2026-11-25 14:14 UTC, 71 symbols, IS = first 70 % (to 2026-11-15 17:22). Account: 300 USDT, risk 1 %, loss cap 3 %, one position, 1 tick stop slippage. Baseline = entry 0.5, SL beyond sweep wick, gate pool (43 setups passed the filters; skips {'MIN_SIZE': 1, 'CONCURRENCY': 4}).

### Account simulation, all variants

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| entry 0.5 · SL range · pool gate | 4 | 0% | -8.92 | 0.00 | -0.75 | 0.07 | 8.9 |
| entry 0.5 · SL sweep · pool gate | 4 | 0% | -11.72 | 0.00 | -0.99 | 0.04 | 11.7 |
| entry 0.618 · SL range · pool gate | 4 | 0% | -11.76 | 0.00 | -1.00 | 0.06 | 11.8 |
| entry 0.618 · SL sweep · pool gate | 3 | 0% | -8.49 | 0.00 | -0.95 | 0.03 | 8.5 |
| entry 0.75 · SL range · pool gate | 3 | 0% | -8.68 | 0.00 | -0.97 | 0.04 | 8.7 |
| entry 0.75 · SL sweep · pool gate | 2 | 0% | -5.75 | 0.00 | -0.96 | 0.00 | 5.8 |
| entry 0.5 · SL range · pool rank | 16 | 38% | -1.52 | 0.94 | -0.03 | 0.03 | 11.9 |
| entry 0.5 · SL sweep · pool rank | 15 | 40% | -8.69 | 0.68 | -0.19 | 0.03 | 15.6 |
| entry 0.618 · SL range · pool rank | 12 | 25% | -13.27 | 0.45 | -0.37 | 0.01 | 16.7 |
| entry 0.618 · SL sweep · pool rank | 8 | 0% | -20.37 | 0.00 | -0.87 | 0.00 | 20.4 |
| entry 0.75 · SL range · pool rank | 8 | 25% | -11.47 | 0.35 | -0.48 | 0.00 | 11.5 |
| entry 0.75 · SL sweep · pool rank | 6 | 0% | -14.62 | 0.00 | -0.83 | 0.00 | 14.6 |
| entry 0.5 · SL range · pool none | 27 | 30% | -10.97 | 0.77 | -0.13 | 0.24 | 18.7 |
| entry 0.5 · SL sweep · pool none | 23 | 35% | -16.11 | 0.64 | -0.24 | 0.12 | 17.2 |
| entry 0.618 · SL range · pool none | 18 | 39% | -2.88 | 0.91 | -0.05 | 0.16 | 15.1 |
| entry 0.618 · SL sweep · pool none | 15 | 27% | -16.71 | 0.48 | -0.38 | 0.15 | 25.6 |
| entry 0.75 · SL range · pool none | 12 | 42% | -2.70 | 0.87 | -0.07 | 0.13 | 11.8 |
| entry 0.75 · SL sweep · pool none | 10 | 30% | -10.92 | 0.47 | -0.37 | 0.08 | 14.9 |

### Setups, fill rate and per-trade R (no account limits)

| Config | Setups | Filled | Fill rate | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|---|---|
| entry 0.5 · SL range · pool gate | 46 | 9 | 20% | 22% | 0.38 | -0.421 | -3.8 |
| entry 0.5 · SL sweep · pool gate | 43 | 9 | 21% | 22% | 0.19 | -0.634 | -5.7 |
| entry 0.618 · SL range · pool gate | 45 | 10 | 22% | 20% | 0.44 | -0.396 | -4.0 |
| entry 0.618 · SL sweep · pool gate | 38 | 8 | 21% | 12% | 0.17 | -0.631 | -5.0 |
| entry 0.75 · SL range · pool gate | 41 | 9 | 22% | 22% | 0.38 | -0.415 | -3.7 |
| entry 0.75 · SL sweep · pool gate | 33 | 4 | 12% | 0% | 0.00 | -0.753 | -3.0 |
| entry 0.5 · SL range · pool rank | 88 | 28 | 32% | 25% | 0.54 | -0.300 | -8.4 |
| entry 0.5 · SL sweep · pool rank | 77 | 26 | 34% | 27% | 0.43 | -0.376 | -9.8 |
| entry 0.618 · SL range · pool rank | 80 | 26 | 32% | 23% | 0.42 | -0.429 | -11.2 |
| entry 0.618 · SL sweep · pool rank | 65 | 19 | 29% | 5% | 0.06 | -0.802 | -15.2 |
| entry 0.75 · SL range · pool rank | 67 | 20 | 30% | 20% | 0.30 | -0.536 | -10.7 |
| entry 0.75 · SL sweep · pool rank | 55 | 13 | 24% | 0% | 0.00 | -0.858 | -11.1 |
| entry 0.5 · SL range · pool none | 156 | 50 | 32% | 28% | 0.64 | -0.232 | -11.6 |
| entry 0.5 · SL sweep · pool none | 134 | 44 | 33% | 32% | 0.61 | -0.247 | -10.9 |
| entry 0.618 · SL range · pool none | 137 | 46 | 34% | 33% | 0.78 | -0.133 | -6.1 |
| entry 0.618 · SL sweep · pool none | 111 | 36 | 32% | 25% | 0.43 | -0.390 | -14.0 |
| entry 0.75 · SL range · pool none | 109 | 35 | 32% | 37% | 0.68 | -0.198 | -6.9 |
| entry 0.75 · SL sweep · pool none | 87 | 23 | 26% | 22% | 0.28 | -0.511 | -11.8 |

### Baseline detail

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| baseline full | 4 | 0% | -11.72 | 0.00 | -0.99 | 0.04 | 11.7 |
| baseline in-sample | 2 | 0% | -5.98 | 0.00 | -1.00 | 0.01 | 6.0 |
| baseline out-of-sample | 2 | 0% | -5.74 | 0.00 | -0.98 | 0.03 | 5.7 |

| Group (per-trade R) | Trades | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|
| longs | 8 | 25% | 0.22 | -0.587 | -4.7 |
| shorts | 1 | 0% | 0.00 | -1.004 | -1.0 |
| weekday 0 | 7 | 29% | 0.27 | -0.528 | -3.7 |
| weekday 4 | 1 | 0% | 0.00 | -1.008 | -1.0 |
| weekday 5 | 1 | 0% | 0.00 | -1.002 | -1.0 |
| fee-free symbols | 7 | 29% | 0.27 | -0.526 | -3.7 |
| fee-paying symbols | 2 | 0% | 0.00 | -1.012 | -2.0 |

| Exit | Trades | Net USDT |
|---|---|---|
| SL | 4 | -11.72 |

Monte Carlo (baseline R, 1000 reshuffles): {'dd95': 3.9071640231956084, 'ruin': 0.0, 'end_median': 0.960928359768044}

## Verdict

Result: **no edge.**
- Setups are not rare (about 860 sweep + close-through days in Run A with no pool filter, 156 in Run B) but only 22-35 % of them are retested to the limit, and the fills that do happen average about 0 R before account limits. Run A (95 days, 5m exec, no pool filter, per-trade R): entry 0.5 sweep-SL PF 0.99 (190 fills), entry 0.5 range-SL PF 0.87 (277 fills, -19.5 R). Account simulation, pool none: PF 0.77-0.87 in most variants (-13 to -42 USDT), only entry 0.75 / range SL is marginally positive (+6.8, PF 1.07).
- The few positive rows are tiny samples and unstable: gate-pool entry 0.75 sweep-SL shows PF 4.9 on 8 fills; the baseline's in-sample PF 2.41 (11 trades) turns into 0 wins in 4 out-of-sample trades.
- Run B (1m exec, the spec resolution, 33 days): all variants negative or flat, baseline gate pool 4 trades, 0 wins (-11.7); pool none PF 0.47-0.91 (10-27 trades).
- Deeper entries (0.618 / 0.75) cut fills without improving expectancy; the spec's key question has a negative answer on this data.
- Fees were small here (many fee-free contracts and limit entries); the stop slippage (1 tick) and failed retests are what remove the edge.
**Verdict: no usable edge on 33-95 days of crypto perp data; not worth paper-trading.**
