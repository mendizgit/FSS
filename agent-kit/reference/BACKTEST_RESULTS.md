# Strategy backtest scoreboard (offline research, archive data)

Code: `backend/research/` (read-only on the archive DB; no orders; nothing in the running TSS is touched).
Per-strategy detail files: `backend/research/results/*.md`. Conventions for every run: 300 USDT, per-symbol
fees from today's MEXC contract detail, 1 tick slippage on market/stop fills, SL before TP in the same bar,
closed bars only, denylist + tradfi zones applied, 70/30 in-sample/out-of-sample split by time.
Reference (live paper strategy, not re-run here): MACD triple divergence, 72 live trades +130.42 (PF >1 so far),
backtest PF 0.87-1.11.

| # | Strategy | Data used | Best honest result | Verdict |
|---|---|---|---|---|
| 1 | EMA9 / VWAP / RSI (spec) | 5m/15m/1h, Aug 2 - Nov 5, 158 symbols | 15m RSI 40/60 TP1.5R: 43 tr, +9.7, PF 1.16 (not robust); spec RSI 30: 1-6 trades; 5m configs PF 0.4-0.8 | No edge |
| 2 | VWAP 2.618σ + ATR levels + volume profile (spec) | 1m→5m (71 symbols), Oct 23 - Nov 25 (33 d); OI gate not testable | Spec as written: **0 trades** (volume ratio max 1.03 vs 1.5 needed). Volume filter OFF + mover-pool gate + ATR confluence: 46 tr, +61.2, PF 1.62, OOS PF 1.10 (17 tr) | Spec unattainable; reduced variant is a lead, unproven |
| 3 | Session Range Sweep (spec) | 1h ranges + 5m exec (Aug 2 - Nov 5, 158 sym) and 1m exec (Oct 23 - Nov 25, 71 sym) | Baseline 15 trades +0.5 PF 1.02 (OOS 4 trades, 0 wins); pool none: 85-277 fills, PF 0.77-0.99, avg R about 0; fill rate 22-35 % | No edge |
| 4 | VWAP / EMA11 / ADX (spec) - re-run | 5m/15m, Aug 2 - Nov 5, 75 fee-free symbols | Spec at 1 tick: 477 tr, -181.6, PF 0.51 (OOS PF 0.82); slippage 0: ADX off +139.9 PF 1.19 -> edge is below fill cost | No edge (matches 11-13 result) |
| 5 | Trend-Momentum (template; blanks filled: top-50 pool, 5m, sessions 00:00 UTC / Asia 01:00 UTC / US 09:30 NY) | 5m, Aug 2 - Nov 5, 161 symbols | ADX>=36: 1,326 trades PF 0.92, avg R -0.065 (OOS PF 1.03 = break-even); account -19.6; walk-forward OOS PF 0.89 | No edge |

## Summary (2026-11-25)

- None of the five strategies shows a robust, cost-surviving edge on the archive data. Strategies 1, 3, 4 (with 1 tick slippage) and 5 are negative or break-even; strategy 2's reduced variant is the only lead.
- Strategy 2 (reduced): VWAP 2.618σ fade with ATR-level confluence and the movers-pool gate, volume-profile filter removed: 46 trades, +61.2, PF 1.62, OOS PF 1.10 on 17 trades. 33 days of data, one regime. To validate: keep recording 1m data and re-run weekly (`backend/research/s2_vwap_sd_vp.py`), or forward paper-test it.
- Common pattern: fee-paying 5m/15m entries lose 0.05-0.15 R per trade to fees and slippage; edges only appear with zero slippage (strategy 4) or in tiny samples.
- Live paper strategy for comparison: MACD triple divergence, 72 live trades +130.42 (see MEMORY.md); its own backtest was PF 0.87-1.11, so live and backtest results of that strategy also disagree by a wide margin.
- Data limits: 5m archive stops 2026-11-05 (archive job records 1m/15m/1h only); 1m exists for 88 symbols from 2026-10-23; no open-interest history; buy/sell volume is a candle approximation; universe is today's contract list (survivorship).
- Reproduce: `cd backend && uv run python research/sN_<name>.py --db-host $(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' tss-db-1)` (per-strategy markdown in `backend/research/results/`). Archive tables are cached as pickles in the session scratch dir (RESEARCH_CACHE env var overrides).

## 6. MACD triple divergence + Trend-Momentum (consolidation, 2026-11-25)

See `backend/research/results/s6_macd_tm_combo.md`. Live engine + paper params, 74 symbols, 32 d of 1m. TM as gate: ADX/direction gates unstable IS vs OOS. TM as second sleeve: -88 USDT (PF 0.48), stacked -2 vs MACD alone +86. One lead: skipping MACD entries in the 60 min after a session open (00:00 UTC / 01:00 UTC / 09:30 NY) gives +274 vs +86, PF 1.25 (IS 1.06, OOS 1.53); in-window trades PF 0.53. Post-hoc, 32 d only; forward-test before use.

## 7. Session-open filter replay + same-coin wait rules (2026-11-26)

`backend/research/s7_shadow_and_repeat_replay.py` (live engine, today's paper parameters, 76 symbols, bars before
2026-11-26 04:00 UTC; each period starts flat at 300 USDT). Run with two contract-fee snapshots because the public
MEXC detail endpoint returns different fee rates between calls (zero-fee contracts: 146 vs 39 in 6 calls; 24 of 27
traded symbols varied). Same snapshot = identical output. Net USDT (PF):

| Variant | PRE low-fee | PRE high-fee | LIVE low-fee | LIVE high-fee |
|---|---|---|---|---|
| Current rules | -5.69 (0.99) | -132.12 (0.81) | +126.50 (1.68) | +59.51 (1.34) |
| Session-open filter 60m | +88.33 (1.10) | -56.70 (0.92) | +178.28 (2.01) | +104.25 (1.64) |
| Wait 5m after SL | -91.70 (0.87) | -164.47 (0.73) | +141.09 (1.79) | +72.67 (1.44) |
| Wait 5m after SL or BE | -123.76 (0.81) | -179.68 (0.69) | +160.95 (1.99) | +84.52 (1.55) |
| Wait 15m after SL or BE | -65.28 (0.91) | -142.57 (0.77) | +137.80 (1.87) | +61.99 (1.43) |
| Wait 30m after SL or BE | -77.07 (0.88) | -150.16 (0.73) | +114.73 (1.78) | +46.48 (1.35) |

- Session filter: better than current rules in all four columns. PRE overlaps the S6 data and the LIVE trades prompted
  the check, so neither is independent; the forward shadow copy is the test.
- Wait rules: every one is worse than current rules in PRE (both snapshots). LIVE gains of the 5m rules do not hold on
  earlier data. Not adopted.
- Replay vs actual (LIVE, low-fee snapshot, 84 actual trades): 53 matched on symbol + entry minute (actual +176.89,
  replay +166.15); 31 actual-only (-21.82); 47 replay-only (-39.65). Rule/denylist changes and restarts differ.

## 8. MACD + ADX >= 36 with +DI/-DI direction (2026-11-26)

`backend/research/s8_macd_adx_di.py` (S7 periods, engine and pinned fee snapshots; 5m Wilder ADX/DMI 14 on bars closed
before the setup bar; 7 variants fixed before the run). Detail: `results/s8_macd_adx_di_specs{,_alt}.md`
(specs = low-fee, specs_alt = high-fee). Net USDT:

| Variant | PRE low-fee | PRE high-fee | LIVE low-fee | LIVE high-fee |
|---|---|---|---|---|
| Current rules | -5.69 | -132.12 | +126.50 | +59.51 |
| Session-open filter 60m | +88.33 | -56.70 | +178.28 | +104.25 |
| Only ADX>=36 | -46.92 | -76.42 | +94.30 | +75.41 |
| Only ADX>=36, DI with trade (long +DI>-DI, short mirrored) | +2.00 | -3.90 | -23.31 | -29.47 |
| Only ADX>=36, DI against trade | -107.45 | -113.38 | +118.71 | +98.92 |
| Skip ADX>=36 with DI against trade | +68.21 | -94.35 | +32.18 | -24.01 |
| Skip ADX>=36 with DI with trade | -85.02 | -170.90 | +165.17 | +83.23 |

- The mirrored ADX+DI rule keeps about 28 % of trades. PRE is break-even (better than current mainly by trading less),
  LIVE is negative in both snapshots against a positive baseline. Not adopted.
- No ADX/DI variant beats current rules in all four columns. 1m and 15m ADX not tested.

## 9. MACD 3-unit-only rule vs current rules and session-open filter (2026-11-26)

`backend/research/s9_macd_units3.py` (S7 periods, engine and pinned fee snapshots; 78 symbols; bars before
2026-11-26 13:00 UTC). With a 04:00 cut-off the LIVE current/filter figures equal S7; PRE differs slightly (78 vs 76
symbols, likely cause). A setup below 3 units is not armed; a re-anchor below 3 units cancels the order. Net USDT (PF):

| Variant | PRE low-fee | PRE high-fee | LIVE low-fee | LIVE high-fee |
|---|---|---|---|---|
| Current rules | -1.56 (1.00) | -132.58 (0.81) | +131.87 (1.63) | +62.59 (1.33) |
| Session-open filter 60m (shadow) | +96.12 (1.10) | -55.96 (0.93) | +184.00 (1.92) | +107.30 (1.58) |
| 3 units only | +23.69 (1.04) | -66.33 (0.87) | +213.29 (2.44) | +143.77 (2.08) |
| 3 units + session filter (extra) | +67.96 (1.12) | -15.44 (0.97) | +234.83 (2.80) | +161.60 (2.39) |

- 3 units only beats current rules on net in all four columns; it is behind the session filter in both PRE columns and
  ahead in both LIVE columns. PRE net without best trade is negative (-19.83 / -100.25).
- Current-rules trades by units, PRE: 3u avg R +0.12 / 0.00, PF 1.18 / 0.95; 1u PF 1.24 / 1.02; 2u PF 0.80 / 0.66.
  The large LIVE lead of 3u (PF 2.63 / 2.14) is not present on earlier data.
- LIVE is not independent (live results prompted the test). Combined variant is post-hoc. No live change.

