# PLANS — previous vs current plan, running setups, paper trading (brief)

updated: 2026-11-25 · companion to MEMORY.md (MEMORY = detailed progress log, this file = short overview)

## 1. Previous plans (all stopped)
| Plan | Period | Result | Status |
|---|---|---|---|
| v4 entry signal + paper trading (Pine v3 gates: 1H M trend, >=2 of 4 factors, SAR, 5m StochRSI) | to 2026-10-28 | 421 trades, PF 0.55 | stopped, code removed 2026-11-06 |
| FGI Pro forward paper test | to 2026-10-31 | -198 USDT, 82 trades | stopped, code removed |
| Backtests: FGI-AB, FGI Pro (+M filter), Main Pine on 90-day archive | Oct-Nov 2026 | all fail after costs (Main Pine -213, PF 0.97) | dropped |
| VWAP / EMA11 / ADX spec | 2026-11-13 | -86.8 USDT, PF 0.80 | dropped |
| Offline factor tests on MACD strategy: nQQE, Banker, Bayesian BBSMA (formula broken) | 2026-11-23 | no robust gain | not in live |
| Guard tests: 24h-turnover floor 3/5/10M | 2026-11-23 | worse (PF 0.71-0.89) | not in live |
Lesson: nothing tested so far shows a robust edge after fees and slippage; judge on live paper results only.

## 2. Current plan
- Single live strategy: **MACD triple divergence on 1m**, paper only. TSS places NO real orders (analysis system).
- Decision point: review at >=100 closed paper trades (now 56). If PF < 1 or equity < ~250 then, treat as no edge.
- Until the review: change one thing at a time, check each change on the live sample first.

## 3. Running setups (what runs in production, docker compose)
| Piece | What it does |
|---|---|
| Data pipeline | universe (6 h), snapshots every 5 min, 15m klines, momentum, classification/movers (15 min), retention |
| Signal job | candidate list: BUY/SELL/bullT/bearT/TD events on 15m (last 3 bars) and 1h (last 2 bars), 4H trend as info; every 5 min |
| Dashboard | http://192.168.2.164:8088 (Signals, Movers, Classification, News, MACD paper panel); Stop/Start via `hold` flag |
| Telegram alerts | OFF |
| Archive job | DB `tss_archive`, top-50 by turnover, intervals 1m/15m/1h, every 15 min |
| Daily pause | data pipeline pauses 00:00-05:00 IST |
| Denylist | 81 stock/ETF/forex/commodity symbols + suffix STOCK_USDT + automatic rule: any MEXC contract with zone `tradfi` (new listings logged: `agent_runs.meta.new_auto_denied`; `scripts/denylist_report.py`) |

## 4. Paper trading setup (MACD triple divergence)
- Spec: `agent-kit/reference/STRATEGY_MACD_TRIPLE_DIVERGENCE.md`; code `domain/macd_triple_div.py`, `domain/macd_engine.py`, `agents/macd_paper.py`; config `macd_paper:` in `backend/config/thresholds.yaml`.
- **Pool:** top-50 USDT perpetuals by 24h turnover, gate: 15m change >=1.5%, RVOL >=1.5, 24h turnover >=1M USDT. Denylist applied.
- **Setups:** REG_BEAR, REG_BULL, HID_BULL, HID_BEAR (hidden needs 15m MACD sign). Needs an S/R level (1h/1d pivots, 0.25 ATR).
- **Units (1-3):** 1 + RSI divergence + lower volume than the earlier pivot, max 3. Risk per trade = units x 0.5% of start-of-day equity.
- **Entry/exit:** stop-entry at X +- 0.236 x small leg + 1 tick; SL at X -+ 1 tick; TP1 at 0.382 of the big leg (closes all, runner off); min RR 1.0; breakeven at +1R; order expires after 20 min; max 2 re-entries after an SL; ONE position at a time across all symbols.
- **Account:** start 300 USDT, max leverage 10x, 1 tick slippage, fees from contract detail.
- **Window:** 05:00-00:00 IST (23:30-18:30 UTC), day/P&L reset 05:00 IST, blackouts 00:00-00:30 and 14:30-15:00 UTC.
- **Daily limits:** profit target 100 USDT (halt rest of day); daily loss cap OFF (since 2026-11-23).
- **Loss guards:** stop cooldown ON (2 SL per symbol per trading day, since 2026-11-25); minimum stop distance built but OFF (`min_stop_pct: 0`); both looked harmful on the 56-trade live sample.
- **Results so far (2026-11-25):** 56 trades, 11 wins, net +106.27 USDT, fees 8.88, equity 406.27. 3-unit TP1 wins carry the result (3u +166.5, 2u -44.4, 1u -15.9); top symbols BULLA, BLESS, ACE.
- **Backtest reference:** spec settings PF 1.11 (142 trades); live-config backtest PF 0.94 (43 symbols) / 0.87 (65 symbols); verdict marginal/unproven.

## 5. How to check results
- Dashboard panel "MACD triple-div paper".
- SQL (details in MEMORY.md "HOW TO CHECK"): `select count(*), count(*) filter (where pnl_usdt>0), round(sum(pnl_usdt)::numeric,2) from macd_paper_trades;`
- Stop paper trading: dashboard Stop, or `macd_paper.enabled: false` in thresholds.yaml + rebuild worker.

## 6. Pending
- Review at >=100 trades (stop cooldown, min stop distance, unit filter, per-symbol results).
- Commit the uncommitted work from 2026-11-24/25 (denylist zones, loss guards, tests) when the user says "commit".
- Browser check of the MACD panel, signal sort and Stop/Start buttons.
