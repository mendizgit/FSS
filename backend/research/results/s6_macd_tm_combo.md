# Strategy 6: MACD triple divergence + Trend-Momentum consolidation

Engine: the live `Engine` with the paper parameters from `thresholds.yaml` (movers pool on, levels on, slippage 1 tick, loss cap 0.0), 74 symbols, 1m archive 2026-10-24 16:42 to 2026-11-25 16:15 UTC (32 days). IS = first 70 % (to 2026-11-16 01:59). Trend-Momentum state: 5m EMA9 vs VWAP anchored at the latest of the three session opens (00:00 UTC, 01:00 UTC, 09:30 New York), 5m ADX14, minutes since that open; read from 5m bars closed before the setup bar. Every row is a full engine re-run, so a skipped setup frees the one-position slot for the next.

## Part A: Trend-Momentum conditions as an entry gate on MACD

| Variant | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD | End equity |
|---|---|---|---|---|---|---|---|---|
| A0 baseline (no filter) | 599 | 24% | +86.42 | 1.08 | +0.025 | 95.72 | 123.5 | 386.4 |
| A1 ADX < 20 | 80 | 25% | +26.55 | 1.20 | +0.217 | 13.57 | 44.8 | 326.6 |
| A2 ADX < 26 | 201 | 25% | -33.01 | 0.93 | -0.024 | 46.40 | 145.7 | 267.0 |
| A3 ADX < 36 | 424 | 25% | +101.22 | 1.11 | +0.033 | 87.64 | 105.7 | 401.2 |
| A4 ADX >= 26 | 484 | 24% | +53.67 | 1.08 | +0.027 | 55.74 | 155.7 | 353.7 |
| A5 ADX >= 36 | 286 | 26% | +7.38 | 1.02 | +0.064 | 35.20 | 94.8 | 307.4 |
| A6 trend-aligned (long if EMA9>VWAP, short if <) | 396 | 23% | -53.76 | 0.93 | -0.098 | 68.57 | 120.5 | 246.2 |
| A7 counter-trend (long if EMA9<VWAP, short if >) | 414 | 24% | +32.79 | 1.06 | +0.037 | 48.43 | 153.8 | 332.8 |
| A8 aligned + ADX >= 26 | 310 | 23% | -20.61 | 0.96 | -0.062 | 47.15 | 80.7 | 279.4 |
| A9 counter-trend + ADX < 26 | 128 | 23% | +17.82 | 1.08 | +0.146 | 24.55 | 80.7 | 317.8 |
| A10 inside TM window (60 min after a session open) | 96 | 22% | -80.03 | 0.53 | -0.240 | 10.62 | 86.1 | 220.0 |
| A11 outside TM window | 519 | 25% | +273.97 | 1.25 | +0.095 | 108.72 | 90.7 | 574.0 |
| A12 TM window + aligned | 63 | 24% | -60.40 | 0.44 | -0.293 | 6.90 | 66.9 | 239.6 |

## In-sample / out-of-sample

| Variant | IS n | IS win | IS net | IS PF | OOS n | OOS win | OOS net | OOS PF |
|---|---|---|---|---|---|---|---|---|
| A0 baseline (no filter) | 365 | 22% | -52.47 | 0.92 | 234 | 28% | +138.89 | 1.35 |
| A1 ADX < 20 | 53 | 25% | +53.65 | 1.75 | 27 | 26% | -27.10 | 0.54 |
| A2 ADX < 26 | 123 | 25% | +71.90 | 1.27 | 78 | 24% | -104.91 | 0.42 |
| A3 ADX < 36 | 261 | 22% | +37.11 | 1.07 | 163 | 29% | +64.11 | 1.19 |
| A4 ADX >= 26 | 292 | 20% | -120.63 | 0.74 | 192 | 29% | +174.30 | 1.75 |
| A5 ADX >= 36 | 171 | 22% | -74.86 | 0.75 | 115 | 32% | +82.24 | 1.52 |
| A6 trend-aligned (long if EMA9>VWAP, short if <) | 240 | 21% | -31.75 | 0.93 | 156 | 26% | -22.01 | 0.92 |
| A7 counter-trend (long if EMA9<VWAP, short if >) | 257 | 19% | -112.09 | 0.69 | 157 | 32% | +144.88 | 1.80 |
| A8 aligned + ADX >= 26 | 191 | 20% | -31.27 | 0.91 | 119 | 27% | +10.67 | 1.05 |
| A9 counter-trend + ADX < 26 | 77 | 23% | +67.01 | 1.50 | 51 | 22% | -49.19 | 0.52 |
| A10 inside TM window (60 min after a session open) | 67 | 19% | -64.78 | 0.51 | 29 | 28% | -15.26 | 0.59 |
| A11 outside TM window | 323 | 22% | +38.49 | 1.06 | 196 | 29% | +235.48 | 1.53 |
| A12 TM window + aligned | 39 | 18% | -55.97 | 0.33 | 24 | 33% | -4.42 | 0.82 |

## Baseline trades split by Trend-Momentum state at entry (diagnostic, no re-run)

| State | Trades | Win | Net USDT | PF | Avg R |
|---|---|---|---|---|---|
| aligned | 265 | 22% | -47.99 | 0.91 | -0.099 |
| counter | 334 | 27% | +134.41 | 1.26 | +0.124 |
| ADX<20 | 55 | 25% | +26.21 | 1.32 | +0.349 |
| ADX20-36 | 293 | 24% | -2.51 | 1.00 | -0.073 |
| ADX>=36 | 251 | 25% | +62.72 | 1.14 | +0.069 |
| TM window | 86 | 22% | -76.96 | 0.55 | -0.236 |
| outside | 513 | 25% | +163.38 | 1.19 | +0.069 |

## Part B: Trend-Momentum as a second sleeve next to MACD

| Sleeve | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| MACD paper (live params) | 599 | 24% | +86.42 | 1.08 | +0.025 | 95.72 | 123.5 |
| Trend-Momentum ADX>=36 (same window) | 75 | 17% | -88.39 | 0.48 | -0.449 | 3.19 | 97.2 |
| Stacked, independent 300 USDT sleeves | 674 | 24% | -1.97 | 1.00 | -0.028 | 98.90 | 166.5 |

Daily PnL correlation MACD vs Trend-Momentum: +0.21 over 33 days. TM account skips: {'CONCURRENCY': 270, 'MIN_SIZE': 2, 'LOSS_CAP': 44}.

Filter counts (setups blocked): A0=0, A1=1497, A2=1194, A3=627, A4=296, A5=779, A6=662, A7=571, A8=858, A9=1404, A10=1383, A11=247, A12=1528.

Best variant by net with >= 15 trades: **A11 outside TM window**.

## Verdict

Trend-Momentum does not add an edge to MACD, either as a gate or as a second sleeve.

- **Gates on ADX and EMA9/VWAP direction are unstable.** Most flip sign between in-sample and out-of-sample (A1/A2/A9 are good IS and bad OOS; A4/A5/A7 are the reverse). With 13 variants on 32 days, treat these as noise.
- **Trend-aligned entries are the weakest direction** (A6 PF 0.93, IS 0.93 / OOS 0.92). Counter-trend is better in total (PF 1.06) but IS PF 0.69, so not reliable. This fits MACD divergence being a reversal setup.
- **One consistent signal: the 60 min after a session open.** MACD trades there (96, 86 in the baseline split) have PF 0.53 (IS 0.51, OOS 0.59), -80 USDT. Skipping them (A11) gives +274 vs +86 baseline, PF 1.25, IS 1.06 / OOS 1.53, same direction in both halves. Caveats: picked after looking at 13 variants, 32 days, one regime. A lead for a forward test, not a rule to ship.
- **Trend-Momentum as a second sleeve loses** (75 trades, -88 USDT, PF 0.48 on this window), so stacking gives -2 vs MACD alone +86. Daily PnL correlation +0.21, so no diversification gain to offset it.
- Baseline here is 599 trades / +86 / PF 1.08 (IS 0.92, OOS 1.35) on 74 non-denylisted symbols with `daily_loss_pct` = 0.0 from the current config. That differs from the live paper count (62 trades), which covers a shorter span; not reconciled.

