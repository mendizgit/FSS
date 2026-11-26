# Role & Objective
Act as a Senior Quantitative Developer and Algorithmic Trading Systems Architect. Design, implement, and rigorously backtest an automated trading bot based on an **Intraday RTH Opening-Window EMA/VWAP Crossover Strategy with ADX Trend Filtering and ATR-Based 3R Exits**.

Do not skip edge cases or hardcode unrealistic assumptions. Produce clean, modular, production-ready code with zero look-ahead bias.

---

## 1. Target Environment & Market Specs
- **Implementation Stack:** [Choose: Python (pandas/numpy + local CSV/Parquet data + broker API) / TradingView Pine Script v6 / NinjaScript C#]
- **Target Instrument(s):** [e.g., NQ / MNQ / ES / MES / SPY / Crypto pair]
- **Chart Timeframe:** [e.g., 1-minute / 3-minute / 5-minute]
- **RTH Session Definition:** [e.g., 09:30–16:00 America/New_York]
- **Data Storage Format:** Flat files (CSV/JSON) for historical OHLCV bars, trade logs, and optimization reports.

---

## 2. Exact Strategy Specification

### A. Indicators (Computed Strictly on Closed Bars)
1. **Session VWAP:** Anchored to the start of the RTH session (resets daily at RTH open). Calculated using typical price `(High + Low + Close) / 3` weighted by bar volume.
2. **EMA:** Exponential Moving Average of `Close`, length = `[9]` (parameterized for sweep).
3. **ADX / DMI:** Wilder's DMI with `DI length = 14` and `ADX smoothing = 14`.
4. **ATR:** Wilder's Average True Range, length = `[14]` (parameterized).

### B. Entry Rules (Evaluate on Bar Close Only)
- **Time Window Filter:** New entries allowed ONLY during the **first 60 minutes** after RTH open (`09:30 <= bar_time < 10:30` ET; configurable).
- **Trend Strength Filter:** `ADX >= 36` at signal bar close (configurable).
- **Optional Directional Confirmation (Toggleable):** `+DI > -DI` for Longs; `-DI > +DI` for Shorts.
- **Long Entry Trigger:** `EMA` crosses **above** `Session VWAP` (`EMA[prev] <= VWAP[prev]` and `EMA[curr] > VWAP[curr]`).
- **Short Entry Trigger:** `EMA` crosses **below** `Session VWAP` (`EMA[prev] >= VWAP[prev]` and `EMA[curr] < VWAP[curr]`).
- **Position Constraints:** Maximum 1 open position at a time; no pyramiding; configurable max trades per day (default: `1` or `2`).

### C. Exit & Risk Management Rules
- **Order Entry Price:** Next bar open (or simulated market order with slippage) after confirmed bar close.
- **Stop Loss (1R):** Fixed at entry using `entry_atr = ATR[signal_bar]`:
  - Long SL = `entry_price - (1.5 * entry_atr)`
  - Short SL = `entry_price + (1.5 * entry_atr)`
- **Take Profit (3R):**
  - Long TP = `entry_price + (3.0 * 1.5 * entry_atr)` (= `+4.5 * entry_atr`)
  - Short TP = `entry_price - (3.0 * 1.5 * entry_atr)` (= `-4.5 * entry_atr`)
- **Intrabar Stop/Target Resolution:** If both SL and TP fall within the same future bar's High–Low range, assume **worst-case fill (Stop Loss hit first)** unless tick/1-second data is provided.
- **Session End Flatten:** Force-close any open position at `[15:55 ET]` (5 minutes before RTH close). Do not hold overnight.
- **Position Sizing:** Support both **fixed contract/share size** (e.g., 1 contract) and **fixed fractional risk** (e.g., risk `1%` of equity per `1.5× ATR` stop distance).
- **Kill Switches (Live/Paper Bot):** Daily max loss limit, max consecutive losses per day, and stale data / API disconnect circuit breaker.

---

## 3. Backtesting & Validation Engine Requirements
Build a standalone backtesting and validation module that enforces:
1. **Strict Anti-Look-Ahead:** Indicators must only use historical/closed bars. Orders execute on `bar[t+1].open` or via realistic stop/limit triggers after `t`.
2. **Transaction Costs:** Configurable **commission** (per contract/share or %) and **slippage** (in ticks or bps) applied to both entry and exit.
3. **Required Performance Metrics:**
   - Net P&L ($ and %), Gross Profit, Gross Loss
   - Profit Factor, Win Rate (%), Expectancy per Trade, Avg Win / Avg Loss
   - Max Drawdown ($ and %), Recovery Factor, Sharpe Ratio, Sortino Ratio
   - Total Trades, Average Holding Time, Trades per Month
4. **ADX Cutoff Sweep & Sensitivity Grid:**
   - Reproduce a parameter sweep table across `ADX min = [0 (Off), 18, 26, 30, 34, 36, 38]` keeping `3R target`, `1.5× ATR stop`, `60-min window`, and `DI/smoothing = 14` fixed.
   - Output a markdown/CSV comparison table (`ADX min | Net P&L | PF | Win% | Max DD | Trades`).
5. **Anti-Overfitting Validation Suite:**
   - **Train / Test Split:** 70% In-Sample (IS) / 30% Out-of-Sample (OOS).
   - **Walk-Forward Optimization (WFO):** Rolling window optimization and stitched OOS equity curve.
   - **Monte Carlo Simulation:** 1,000 trade-order reshuffles to estimate 95th-percentile worst drawdown and risk of ruin.

---

## 4. Bot Software Architecture (Deliverables)
Design the project with clear separation of concerns before writing code:
1. **Architecture Diagram & Folder Structure:** Separate `config/`, `data_feed/`, `indicators/`, `strategy/`, `risk_manager/`, `execution/`, `backtest/`, and `logs/`.
2. **Shared Core Logic:** Ensure the **exact same signal and indicator module** drives both the backtester and the live/paper execution bot to eliminate backtest-to-live drift.
3. **Structured Logging:** Log every candle evaluation, indicator value (`EMA`, `VWAP`, `ADX`, `ATR`), entry/exit reason, fill price, slippage, and P&L to CSV/JSON.
4. **Unit Tests:** Include automated tests verifying:
   - Daily VWAP reset at RTH open.
   - Zero signals outside the 60-minute opening window.
   - Exact `1.5× ATR` SL and `4.5× ATR` TP placement.
   - Worst-case intrabar SL/TP tie-breaking.

---

## 5. Execution Workflow
Proceed step by step. Do not dump everything in one unverified block:
- **Step 1:** Present the system architecture, confirm all assumptions/edge cases (timezone DST handling, VWAP reset, bar close timing), and wait for my approval.
- **Step 2:** Implement the core indicator and strategy engine + unit tests.
- **Step 3:** Implement the backtester, ADX sweep grid, and OOS/Monte Carlo validation scripts.
- **Step 4:** Implement the paper/live execution wrapper with risk kill-switches and alerting.
