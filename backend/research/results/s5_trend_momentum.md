# Strategy 5: Trend-Momentum (opening-window EMA9/VWAP cross + ADX + ATR 3R)

Spec: `agent-kit/reference/Trend-Momentum Strategy.md` (template with blanks). Blanks filled as documented in `backend/research/s5_trend_momentum.py`: top-50 pool by 24h turnover (denylist applied), 5m, sessions = 00:00 UTC, Asia open (09:00 HKT = 01:00 UTC), US open (09:30 New York, DST aware); 60 min entry window; flatten 6h25m after the open. Data 2026-08-02 16:30 to 2026-11-05 09:45 UTC, 161 symbols, 1 tick slippage, per-symbol fees, SL 1.5 ATR, TP 4.5 ATR, one trade per symbol per session. IS = first 70 % (to 2026-10-07 23:46).

## ADX sweep, all three sessions, no DI confirmation (per-trade R, every selected signal counted)

| Config | Trades | Win | PF | Avg R | Sum R | IS PF (n) | OOS PF (n) |
|---|---|---|---|---|---|---|---|
| ADX >= 0 | 7397 | 25% | 0.88 | -0.091 | -676.6 | 0.86 (5244) | 0.94 (2153) |
| ADX >= 18 | 5633 | 25% | 0.89 | -0.083 | -469.9 | 0.86 (3990) | 0.97 (1643) |
| ADX >= 26 | 3270 | 25% | 0.89 | -0.085 | -279.1 | 0.86 (2266) | 0.97 (1004) |
| ADX >= 30 | 2352 | 25% | 0.88 | -0.097 | -228.1 | 0.85 (1598) | 0.94 (754) |
| ADX >= 34 | 1618 | 26% | 0.89 | -0.088 | -142.3 | 0.84 (1058) | 0.97 (560) |
| ADX >= 36 | 1326 | 26% | 0.92 | -0.065 | -86.1 | 0.85 (845) | 1.03 (481) |
| ADX >= 38 | 1098 | 26% | 0.90 | -0.079 | -87.1 | 0.84 (682) | 1.00 (416) |

## Same sweep through the account (300 USDT, 1 %, one position, 3 % cap)

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| ADX >= 0 | 333 | 24% | -98.79 | 0.85 | -0.11 | 17.56 | 122.1 |
| ADX >= 18 | 333 | 25% | -64.72 | 0.90 | -0.06 | 18.12 | 108.1 |
| ADX >= 26 | 327 | 23% | -118.16 | 0.80 | -0.14 | 17.62 | 144.1 |
| ADX >= 30 | 312 | 25% | -94.88 | 0.83 | -0.11 | 15.58 | 114.4 |
| ADX >= 34 | 275 | 25% | -89.29 | 0.85 | -0.12 | 14.26 | 141.9 |
| ADX >= 36 | 273 | 28% | -19.62 | 0.97 | -0.01 | 15.33 | 70.2 |
| ADX >= 38 | 239 | 26% | -71.37 | 0.85 | -0.10 | 11.15 | 78.0 |

## By session

| Config | Trades | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|
| UTC00 · ADX >= 0 | 2500 | 24% | 0.87 | -0.105 | -263.2 |
| UTC00 · ADX >= 36 | 441 | 21% | 0.68 | -0.262 | -115.8 |
| ASIA · ADX >= 0 | 2422 | 26% | 0.93 | -0.057 | -138.9 |
| ASIA · ADX >= 36 | 451 | 29% | 1.07 | +0.052 | +23.5 |
| US · ADX >= 0 | 2475 | 25% | 0.86 | -0.111 | -274.5 |
| US · ADX >= 36 | 434 | 28% | 1.02 | +0.014 | +6.1 |

## DI confirmation and pool filter variants

| Config | Trades | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|
| ALL · ADX >= 0 + DI confirm | 6365 | 25% | 0.88 | -0.096 | -613.3 |
| ALL · ADX >= 26 + DI confirm | 2853 | 25% | 0.89 | -0.086 | -244.5 |
| ALL · ADX >= 36 + DI confirm | 1196 | 26% | 0.91 | -0.067 | -80.4 |
| ALL · ADX >= 0 · no pool filter | 27822 | 25% | 0.86 | -0.116 | -3220.9 |
| ALL · ADX >= 36 · no pool filter | 4926 | 26% | 0.86 | -0.109 | -539.4 |

## Walk-forward (train 30 d picks the ADX threshold by avg R, test next 15 d, step 15 d), stitched OOS

| Config | Trades | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|
| stitched OOS | 2967 | 25% | 0.89 | -0.083 | -245.8 |

Thresholds chosen per fold: 2026-09-01: ADX>=0 (train avgR -0.110, test n=1305); 2026-09-16: ADX>=0 (train avgR -0.019, test n=1226); 2026-10-01: ADX>=38 (train avgR -0.035, test n=199); 2026-10-16: ADX>=38 (train avgR -0.026, test n=237)

## ADX >= 36 (spec default) detail

| Exit | Trades | Avg R | Sum R |
|---|---|---|---|
| FLAT | 67 | +0.774 | +51.8 |
| SL | 966 | -1.049 | -1013.6 |
| TP | 293 | +2.988 | +875.6 |

Account skips: {'CONCURRENCY': 934, 'LOSS_CAP': 114, 'MIN_SIZE': 5}. Monte Carlo (1000 reshuffles of the per-trade R, 1 % risk per R): {'dd95': 80.34456037277025, 'ruin': 100.0, 'end_median': 0.35073606868889307}

## Verdict

Result: **no edge in any session.**
- Per-trade R (every selected signal, 5m, 161 symbols, 95 days): the ADX sweep is negative at every threshold (PF 0.88-0.92, avg R -0.065 to -0.097, 1,098-7,397 trades). ADX >= 36 (the spec default) is the least bad: PF 0.92, avg R -0.065 over 1,326 trades; in-sample PF 0.85, out-of-sample PF 1.03 (481 trades), which is break-even, not an edge. ADX >= 38 OOS PF 1.00. Filtering by ADX does not raise the average; it only lowers the trade count.
- A 3R target on a 1.5 ATR stop needs a 25 % win rate to break even before costs; the win rate is 25-26 % so fees and 1 tick slippage push it just below zero. Exit mix at ADX >= 36: SL 966 trades (-1.05 R each), TP 293 (+2.99 R), time flatten 67 (+0.77 R).
- By session at ADX >= 36: Asia +23.5 R (PF 1.07, 451 trades), US +6.1 R (PF 1.02), 00:00 UTC -115.8 R (PF 0.68). None is a robust edge; the Asia and US figures are within noise of break-even.
- Account simulation (300 USDT, 1 %, one position at a time): ADX >= 36 -19.6 USDT (PF 0.97, 273 trades, max DD 70); other thresholds -65 to -118 USDT. Concurrency skipped 934 signals, because many symbols cross EMA/VWAP at the open together. Monte Carlo on the per-trade R: median end equity 0.35x with 1 % risk per R (100 % of runs below 50 % of start), i.e. a negative expectancy compounds to ruin.
- DI confirmation does not help (PF 0.88-0.91). Dropping the top-50 pool filter is worse (PF 0.86, 27,822 trades). Walk-forward (30 d train / 15 d test) stitched OOS: PF 0.89, avg R -0.083 over 2,967 trades.
**Verdict: no edge on crypto perps; the equity-index opening-range logic does not transfer to 24/7 crypto session opens. Not worth paper-trading.**
