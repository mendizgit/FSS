# Strategy 2: VWAP 2.618 sigma + ATR levels + volume profile (spec STRATEGY_VWAP_SD_VOLUME_PROFILE.md v1.2)

Data: archive 1m (5m built from 1m), 1h (daily levels), 15m (pool, ADX), 2026-10-23 16:42 to 2026-11-25 14:15 UTC, 71 symbols with 1m data (denylist + tradfi zones + BTC/ETH/BNB removed). Only about 33 days exist at 1m, so samples are small. 300 USDT, risk 1 %, loss cap 3 %, one position, per-symbol fees, 1 tick slippage. OI gate OFF (no OI history), buy/sell = CLV approximation. IS = first 70 % (to 2026-11-15 17:23).

Setup funnel skips (all variants summed): {'LOW_RR': 8170, 'MAX_ATTEMPTS': 29933, 'NO_ROOM': 2242}

Volume-ratio diagnostics (all setups, pool none): n=892, ratio NaN (fewer than 20 non-empty bins or too few 1m bars)=19; ratio quantiles p10/p50/p90/max = 0.02/0.08/0.27/1.03; non-empty bins p10/p50/p90 = 27/52/116

## Account simulation (baseline and one-at-a-time variants)

| Config | Trades | Win | Net USDT | PF | Avg R | Fees | Max DD |
|---|---|---|---|---|---|---|---|
| **Spec baseline** (rev 0.5, ATR-level confluence, trail 1.0, side_mult 1.5, gate pool) | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
|   baseline in-sample | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
|   baseline out-of-sample | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
| pool = rank | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
| pool = none | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
| side_mult 1.0 (data-driven; spec is 1.5) | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
|    in-sample | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
|    out-of-sample | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
| side_mult 0.5 (data-driven; spec is 1.5) | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
|    in-sample | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
|    out-of-sample | 0 | 0% | +0.00 | 0.00 | +0.00 | 0.00 | 0.0 |
| side_mult 0.25 (data-driven; spec is 1.5) | 6 | 17% | -11.08 | 0.26 | -0.62 | 0.00 | 15.1 |
|    in-sample | 2 | 0% | -6.19 | 0.00 | -1.04 | 0.00 | 6.2 |
|    out-of-sample | 4 | 25% | -4.90 | 0.45 | -0.41 | 0.00 | 8.9 |
| side_mult 0.1 (data-driven; spec is 1.5) | 21 | 33% | +27.96 | 1.62 | +0.45 | 0.41 | 19.0 |
|    in-sample | 14 | 29% | +21.41 | 1.67 | +0.52 | 0.29 | 19.0 |
|    out-of-sample | 7 | 43% | +6.55 | 1.50 | +0.30 | 0.11 | 6.9 |
| volume profile filter OFF (gate pool) | 46 | 37% | +61.23 | 1.62 | +0.43 | 1.10 | 25.7 |
|    in-sample | 29 | 41% | +57.01 | 2.05 | +0.62 | 0.39 | 25.7 |
|    out-of-sample | 17 | 29% | +4.22 | 1.10 | +0.09 | 0.71 | 21.8 |
|    ex-best-symbol (HBAR_USDT) | 45 | 36% | +42.77 | 1.44 | +0.30 | 1.10 | 32.5 |
|    ex-best-day (2026-11-21) | 43 | 35% | +39.27 | 1.41 | +0.31 | 0.93 | 29.5 |
| [VP off] rev_atr 0.3 | 60 | 30% | +65.90 | 1.47 | +0.35 | 2.34 | 32.1 |
| [VP off] rev_atr 0.75 | 36 | 39% | +23.05 | 1.32 | +0.22 | 0.78 | 24.1 |
| [VP off] trail_atr 0.75 | 48 | 38% | +74.14 | 1.72 | +0.48 | 1.15 | 25.8 |
| [VP off] trail_atr 1.5 | 48 | 38% | +60.89 | 1.61 | +0.40 | 1.13 | 25.6 |
| [VP off] trend_guard ON | 37 | 35% | +34.80 | 1.45 | +0.32 | 0.96 | 19.0 |
| [VP off] pool = rank | 211 | 34% | +16.62 | 1.04 | +0.04 | 10.25 | 61.3 |
| [VP off] pool = none | 245 | 30% | -62.24 | 0.87 | -0.08 | 20.11 | 80.8 |
| [VP off] NO ATR-level confluence, gate pool | 92 | 33% | -15.54 | 0.91 | -0.05 | 3.08 | 67.9 |
| [VP off] NO confluence, pool none | 371 | 36% | -68.41 | 0.90 | -0.06 | 29.14 | 111.1 |

VP-off concentration: top symbols [('HBAR_USDT', 18.5), ('BLESS_USDT', 17.5), ('BTW_USDT', 15.1)], top days [('2026-11-21', 22.0), ('2026-11-17', 19.0), ('2026-11-14', 18.0)]; ex-best-symbol [45, '36%', '+42.77', '1.44', '+0.30'], ex-best-day [43, '35%', '+39.27', '1.41', '+0.31']

## Per-trade R view (volume filter OFF, gate pool, ATR confluence; no account limits)

| Group | Signals | Win | PF | Avg R | Sum R |
|---|---|---|---|---|---|
| VP pass (ratio >= 1.5), gate pool | 0 | 0% | 0.00 | +0.000 | +0.0 |
| VP all (no volume filter), gate pool | 81 | 41% | 2.04 | +0.632 | +51.2 |
| VP fail only (shadow), gate pool | 81 | 41% | 2.04 | +0.632 | +51.2 |
| ATR level 0.236 | 13 | 23% | 0.59 | -0.319 | -4.2 |
| ATR level 0.382 | 15 | 47% | 2.39 | +0.754 | +11.3 |
| ATR level 0.618 | 15 | 27% | 0.97 | -0.024 | -0.4 |
| ATR level 1.0 | 19 | 42% | 1.99 | +0.589 | +11.2 |
| ATR level 1.236 | 14 | 43% | 2.76 | +1.032 | +14.4 |
| ATR level 1.618 | 5 | 100% | inf | +3.758 | +18.8 |
| UTC hour 00-03 | 8 | 25% | 0.67 | -0.254 | -2.0 |
| UTC hour 04-07 | 7 | 43% | 2.29 | +0.748 | +5.2 |
| UTC hour 08-11 | 6 | 50% | 2.56 | +0.796 | +4.8 |
| UTC hour 12-15 | 39 | 49% | 3.04 | +1.079 | +42.1 |
| UTC hour 16-19 | 6 | 0% | 0.00 | -1.029 | -6.2 |
| UTC hour 20-23 | 15 | 40% | 1.80 | +0.489 | +7.3 |
| longs | 43 | 37% | 1.44 | +0.282 | +12.1 |
| shorts | 38 | 45% | 2.82 | +1.029 | +39.1 |

Exit mix, volume filter OFF variant:

| Exit | Trades | Net USDT |
|---|---|---|
| SL | 29 | -98.20 |
| TP2 | 2 | +16.00 |
| TRAIL | 15 | +143.44 |

Monte Carlo (VP-off variant R, 1000 reshuffles): {'dd95': 11.349381800386915, 'ruin': 0.0, 'end_median': 1.2047867072293608}

## Verdict

Result: **the spec as written trades nothing; a reduced version looks promising but is unproven.**
- **Volume-profile filter is unattainable.** Across 892 setups the zone-to-session buy/sell volume ratio has median 0.08 and maximum 1.03, so `side_mult` 1.5 (and 1.0, 0.5) passes zero setups. This is the spec's own "known issue": price at 2.618 sigma is rarely visited, so the zone is thin. Only at side_mult 0.1 do trades appear (21 trades, +28.0, PF 1.62), which is no longer a "buy-heavy" test.
- **Volume filter OFF, movers-pool gate, ATR-level confluence:** 46 trades, +61.23, PF 1.62, max DD 25.7 (10 % of the account scale used), win 37 %. In-sample PF 2.05 (29 trades), **out-of-sample PF 1.10 (17 trades, +4.2)**. Ex-best symbol (HBAR) PF 1.44; ex-best day PF 1.41. Profit comes from the trailing stop (15 TRAIL exits +143 vs 29 SL -98).
- **What carries the result:** the pool gate and the ATR-level confluence together. Pool = rank-only PF 1.04, pool = none PF 0.87; no confluence PF 0.91 (gate pool) and 0.90 (no pool). 42 of 51 R come from 12:00-15:59 UTC (US open); shorts PF 2.8 vs longs 1.4.
- Settings are stable around the baseline (rev 0.3/0.5/0.75: PF 1.47/1.62/1.32; trail 0.75/1.0/1.5: PF 1.72/1.62/1.61; trend guard on: PF 1.45).
- **Limits:** only 33 days of 1m data (Oct 23 - Nov 25), 46 trades, one market regime; OI gate and real buy/sell split were not testable; the OOS half is barely positive.
**Verdict: not ready for paper trading as specified (zero signals). The volume-profile-free variant is the first lead worth forward-testing; it needs more days (record forward) before it can be called an edge.**
