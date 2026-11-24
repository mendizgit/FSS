# Strategy Spec — MACD Triple Divergence (TSS)

**Status:** Draft v1.2 · **Market:** MEXC USDT-M futures · **Universe:** TSS top-50 movers pool
**Source:** David's MACD + RSI + Volume + Fibonacci divergence method (graphic, 2026)
**Role in TSS:** state-only signal module. Emits events; Signal Agent decides the next move.

**Core idea:** near the end of a move, price often retraces ~2/3 of it. Trade that retracement. Divergence tells you the move is ending. **MACD divergence is mandatory** — no MACD divergence = no trade, regardless of RSI/volume/order flow.

**v1.1 changes:** universe = TSS top-50 · unit risk 0.5 % (max 1.5 %) · daily profit target 3 % · fees included · order flow + absorption layer (§9).
**v1.2 changes:** account mode = `separate` · order flow = tag-only · daily loss cap = 3 % (2 full stops).

---

## 1. Parameters (all configurable)

| Key | Default | Notes |
|---|---|---|
| `universe` | TSS top-50 pool | Same gates as TSS: ≥1.5 % 15m change, RVOL ≥ 1.5×, $1M 24h turnover, $500k OI |
| `level_tfs` | `1d`, `1h` | Support/resistance timeframes |
| `entry_tf` | `1m` | Divergence + entry. MEXC has no 30s klines |
| `target_tf` | `15m` | "One level up" for the whole move |
| `macd` | 12 / 26 / 9 | EMA-based. Fast line = MACD line, slow line = signal |
| `rsi_len` | 14 | Wilder |
| `atr_len` | 14 | Wilder |
| `pivot_lr` | 3 / 3 | Left/right bars for confirmed pivots on `entry_tf` |
| `div_lookback` | 5–60 bars | Allowed distance between prior pivot and new extreme |
| `ind_peak_win` | ±3 bars | Window to read indicator peak/trough around prior pivot |
| `level_pivot_len` | 5 | Pivot length for S/R on `1d` and `1h` |
| `level_tol_atr` | 0.25 | Extreme must be within 0.25 × ATR14(1h) of a level |
| `require_level` | true | Setup only valid at a marked S/R level |
| `fib_entry` | 0.236 | Entry trigger level (small fib) |
| `fib_tp1` | 0.382 | Target 1 (big fib) |
| `fib_tp2` | 0.667 | Target 2 — "two-thirds" (big fib, runner only) |
| `tick` | contract `priceUnit` | From MEXC contract detail, per symbol |
| `fees` | contract maker/taker | From MEXC contract detail; 0 for fee-free symbols |
| `order_ttl` | 20 bars | Cancel unfilled pending entry |
| `max_reentries` | 2 | Per setup (same prior pivot) |
| `unit_risk_pct` | 0.5 % | Per confirming divergence |
| `max_units` | 3 | MACD + RSI + volume → max 1.5 % |
| `min_rr` | 1.0 | Entry→TP1 vs entry→SL, **after fees**. Addition, not in source |
| `be_trigger_r` | 1.0 | Move SL to BE after +1R |
| `be_buffer` | round-trip fees + 1 tick | BE never locks a fee loss |
| `runner_mode` | false | false = beginner: close all at TP1 |
| `daily_loss_pct` | 3.0 % | = 2 full-size stops (2 × 1.5 %) |
| `daily_profit_pct` | 3.0 % | Hit → done for the day |
| `blackouts_utc` | `00:00–00:30`, `14:30–15:00` | Crypto analog of "skip the open". US cash open = 13:30 UTC in summer |
| `start_capital` | 300 USDT | Own paper account |
| `account_mode` | `separate` | Own balance, P&L, halts, concurrency (§8) |
| `max_leverage` | 10× | Skip if required leverage exceeds |
| `max_concurrent` | 1 | Open positions in this module's account |
| `macd_fail_short` | false | Source only shows the long version |
| `of_enabled` | true | Order flow + absorption layer (§9) |
| `of_mode` | `tag` | Evaluate + log only. `unit` reserved; not enabled in v1 |

All calculations use **closed candles only**.

---

## 2. Indicators

Per symbol:
- `entry_tf`: MACD line, signal, histogram (`hist = MACD − signal`), RSI14, volume, ATR14, confirmed pivots.
- `target_tf`: confirmed pivots (origin of the big move).
- `1d`, `1h`: pivot highs/lows → S/R levels; ATR14(1h).
- Order flow (§9): per-1m buy/sell taker volume, delta, CVD, from the trade stream.

**Warm-up:** symbols enter the pool dynamically. Load ≥ 300 bars of `1m`, 100 of `15m`, 200 of `1h`, 60 of `1d` via REST on pool entry before evaluating.

---

## 3. Levels (Step 1 — "find the position")

1. Collect confirmed pivot highs/lows (`level_pivot_len`) — `1d`: last 60 bars, `1h`: last 200 bars — plus previous UTC day high/low.
2. Merge levels closer than `level_tol_atr × ATR14(1h)`.
3. A new extreme **X** is "at a level" if it is within tolerance of a level, or pierced it.
4. **Never pre-place limit orders at levels.** Levels only qualify a setup; entry needs divergence.

---

## 4. Setup detection (`entry_tf`)

Notation: **P1** = prior confirmed pivot, **X** = new extreme candidate, **A** = opposite extreme between P1 and X. `d = +1` long, `−1` short.

### 4.1 Regular bearish (top) → SHORT
- P1 = confirmed pivot high, 5–60 bars back.
- A = lowest low between P1 and now.
- X = current bar high > P1 high, and highest high since A.
- **MACD div (required):** `max(MACD, A→now) < max(MACD, P1 ± 3)`.
- RSI div (+1 unit): `max(RSI, A→now) < max(RSI, P1 ± 3)`.
- Volume div (+1 unit): `vol[X bar] < vol[P1 bar]`.

### 4.2 Regular bullish (bottom) → LONG
Mirror: new low below P1 low; MACD/RSI troughs higher; volume at X lower than at P1.

### 4.3 Hidden bullish → LONG (trend continuation)
- P1 = confirmed pivot low. X = higher low (`X > P1 low`), lowest low since A.
- MACD trough at X **lower** than at P1.
- Trend context: `target_tf` MACD line > 0. **Assumption, configurable.**
- Hidden bearish → SHORT = mirror.

### 4.4 MACD failure → LONG (rare, high conviction)
- Price makes new low X < P1 low (P1 within `div_lookback`).
- `hist > 0` throughout (fast line stays above slow).
- Within 10 bars of X: `min(hist) ≤ 0.25 × max(hist of current positive run)`.
- Trigger: `hist[t] > hist[t−1]` (hooks up without crossing).
- Units = `max_units` (source: "up to 10 lots" — capped here).
- Short mirror only if `macd_fail_short = true`.

### 4.5 Never a trigger on their own
RSI leaving OB/OS, MACD golden/death cross, volume alone, order flow alone.

---

## 5. Entry, stop, targets (Fibonacci)

```
leg_small = |A − X|
entry     = X + d × 0.236 × leg_small + d × tick      # stop order, 1 tick through 23.6
SL        = X − d × tick                                # 1 tick beyond the extreme

O         = origin of the big move on target_tf        # most recent confirmed pivot beyond A
leg_big   = |O − X|
TP1       = X + d × 0.382 × leg_big − d × tick          # 1 tick in front of 38.2
TP2       = X + d × 0.667 × leg_big − d × tick          # runner only
```

Short example: high X = 100, A = 90, O = 70 → entry 97.64 − tick, SL 100 + tick, TP1 88.54 + tick, TP2 79.99 + tick.

**Validity checks (skip with reason):**
- TP1 not beyond entry → `NO_ROOM`
- Net-of-fees `(entry→TP1) / (entry→SL) < min_rr` → `LOW_RR`
- Price already beyond entry level when armed → `LATE`

---

## 6. Order lifecycle

| State | Transition |
|---|---|
| IDLE → ARMED | Setup valid at level → place pending stop entry |
| ARMED → re-anchor | New extreme beyond X → recompute X, entry, SL; re-check divergence |
| ARMED → CANCELLED | Divergence lost · `order_ttl` hit · price reaches TP1 unfilled · blackout starts · daily halt · symbol leaves pool |
| ARMED → OPEN | Stop entry filled |
| OPEN → re-arm | SL hit and divergence vs same P1 still holds → new setup (≤ `max_reentries`) |

Symbol leaving the top-50 pool cancels pending arms; **open positions are still managed** until exit.

---

## 7. Position sizing & management

```
units      = 1 (MACD) + 1 if RSI div + 1 if volume div      # failure setup = max_units
unit_risk  = start_of_day_equity × unit_risk_pct             # $300 → $1.50
risk_usd   = units × unit_risk                               # 1 → $1.50, 2 → $3.00, 3 → $4.50
qty        = risk_usd / (|entry − SL| + round-trip fee per unit price)
lev_req    = qty × entry / equity
skip if lev_req > max_leverage or qty < MEXC min contract size
```

Order flow does **not** change units (`of_mode = tag`).

| Rule | Behaviour |
|---|---|
| Beginner (`runner_mode=false`) | Close 100 % at TP1 |
| Runner (`runner_mode=true`, units ≥ 2) | Close (units−1)/units at TP1, 1 unit to TP2 |
| Breakeven | At +`be_trigger_r` R or TP1 hit → SL = entry ± `be_buffer` |
| Stop moves | Only toward profit. Never widen; never move while losing |
| SL + TP same bar | Assume SL first |

---

## 8. Account rules (UTC day, this module's own account)

**`account_mode = separate`:** this module has its own 300 USDT paper balance, own daily P&L, own halts and own concurrency slot. The VWAP/EMA/ADX module's halts (incl. its first-win rule) never block this module, and vice versa.

| Rule | Behaviour |
|---|---|
| Daily loss cap | Realized ≤ −3 % ($9.00 at $300) → no new entries until 00:00 UTC |
| Daily profit target | Realized ≥ +3 % ($9.00 at $300) → no new entries until 00:00 UTC |
| Blackouts | No new arms/entries; open positions managed normally |
| Open positions at halt | Run to normal SL/TP |
| Concurrency | Max `max_concurrent` open positions |

Note: a full-size 3-unit stop = 1.5 %, so 2 full stops end the day. A 1-unit stop = 0.5 %.

---

## 9. Order flow & absorption layer (tag-only)

**Rule:** evaluation layer only. Never triggers, vetoes or sizes a trade. MACD divergence still required. Source: "uses order flow, only as a bonus".

### 9.1 Data
- MEXC futures WebSocket trade stream per pool symbol (`sub.deal`): price, volume, taker side, timestamp. **Verify field names against MEXC API docs.**
- Aggregate to `entry_tf` (1m) bars in memory; persist **bars, not raw ticks**:
  `buy_vol`, `sell_vol`, `delta = buy_vol − sell_vol`, `cvd` (cumulative, no daily reset), `trades`, `max_print`.
- Subscribe on pool entry, unsubscribe on exit.
- Order-book depth (`sub.depth`): **not used** (heavier, spoofable).

### 9.2 Signals (short; long = mirror)
| Flag | Condition |
|---|---|
| `OF_DELTA_DIV` | Price X > P1 high, but `max(cvd, A→X) < max(cvd, P1 ± 3)` — buyers pushed less into the new high |
| `OF_ABSORPTION` | On X bar or X ± 1: `delta ≥ 2.0 × avg(|delta|, 20)` **and** `(close − open) ≤ 0.2 × ATR14(1m)` — heavy aggressive buying, price didn't advance |
| `OF_CONFIRMED` | `OF_DELTA_DIV` or `OF_ABSORPTION` |
| `OF_NA` | < 60 bars of order-flow history for this symbol (P1 not covered) |

Params: `abs_delta_mult` 2.0, `abs_avg_len` 20, `abs_progress_atr` 0.2, `of_min_history` 60 bars.

### 9.3 Use
- Flags added to `DIVERGENCE_DETECTED` / `ARMED_*` events and the trade log.
- Review after ≥ 100 closed trades: compare expectancy of `OF_CONFIRMED` vs not. Only then decide whether to enable `of_mode = unit`.

### 9.4 Testing limitation
- MEXC REST only returns **recent** trades → no historical order flow for backtests.
- Kline backtest (§11) runs **without** the OF layer.
- OF layer is validated by **forward paper testing**. Start recording trade-stream bars as early as possible.

---

## 10. Events emitted

| Event | Payload |
|---|---|
| `LEVELS_UPDATED` | symbol, levels[] |
| `DIVERGENCE_DETECTED` | symbol, type (`REG_BEAR`/`REG_BULL`/`HID_BULL`/`HID_BEAR`/`MACD_FAIL`), macd, rsi, vol flags, of flags, units |
| `ARMED_LONG` / `ARMED_SHORT` | symbol, entry, sl, tp1, tp2, units, rr, of flags |
| `REANCHORED` | symbol, new X, new entry/sl |
| `ARM_CANCELLED` | symbol, reason |
| `ENTRY_LONG` / `ENTRY_SHORT` | symbol, entry, sl, qty, notional, lev_req, risk_usd |
| `TP1_HIT` / `TP2_HIT` | symbol, price, pnl, fees, r_multiple |
| `SL_TO_BE` | symbol, new_sl |
| `SL_HIT` | symbol, price, pnl, fees, r_multiple |
| `ENTRY_SKIPPED` | symbol, reason (`NO_ROOM`, `LOW_RR`, `LATE`, leverage, min size, gate, concurrency) |
| `DAILY_HALT` | reason (`LOSS_CAP` / `PROFIT_TARGET`), day_pnl |
| `DAY_RESET` | start_of_day_equity |

All events carry `module = MACD_TRIPLE_DIV` and `account_id`.

---

## 11. Backtest harness (klines only)

- Replay MEXC futures klines: `Min1`, `Min15`, `Min60`, `Day1`. Higher-TF values read only from bars closed before the entry bar closes (no lookahead).
- Universe replay: rebuild the top-50 pool per 15m step from historical klines (approximation; OI floor not reconstructable → document).
- Pivots usable only after `pivot_right` bars have closed.
- Stop-entry fill at level if bar range crosses it; if bar opens beyond → fill at open.
- Fees: per-symbol contract fees; slippage default 1 tick.
- Report: trades, win rate, profit factor, avg R, max DD, equity curve, days halted by LOSS_CAP vs PROFIT_TARGET.
- **Break down by:** setup type · units (1/2/3) · beginner vs runner · with/without `require_level` · fee-free vs fee-paying symbols.
- Key question: do 3-unit setups beat 1-unit setups on expectancy?

---

## 12. Acceptance tests

1. No arm without MACD divergence, even if RSI + volume + order flow agree.
2. Units = 1/2/3 matches MACD/RSI/volume flags; MACD failure = `max_units`.
3. Order-flow flags never change size, entry or veto a trade.
4. Entry/SL/TP prices match §5 formulas to the tick on a fixture.
5. New extreme before fill re-anchors the order; lost divergence cancels it.
6. SL never moves against the position; BE only after +1R or TP1; BE covers fees.
7. Beginner mode closes 100 % at TP1.
8. After −3 % or +3 % realized: zero new entries; open position still managed.
9. VWAP module halt does not block this module, and vice versa.
10. No arms inside blackout windows.
11. Symbol leaving pool cancels arms but keeps managing the open position.
12. Delta/CVD bars match a hand-aggregated trade fixture exactly.
13. `OF_NA` when order-flow history < 60 bars.
14. MACD/RSI match TradingView on reference data (±0.1 %).
15. Same-bar SL + TP resolves to SL.

---

## 13. Deviations from source

| Source | TSS version | Why |
|---|---|---|
| 30s chart (Nasdaq) | 1m | MEXC klines start at 1m |
| Tick = 0.25 pt (NQ) | Contract `priceUnit` | Per-symbol |
| Skip the opening session | UTC blackouts | Crypto is 24/7 |
| Up to 10 lots on MACD failure | Capped at 3 units | 1.5 % max trade risk |
| Order flow as bonus | Tag-only layer | Not backtestable on MEXC history |
| — | `min_rr`, BE at +1R, hidden-div trend filter | Needed to make rules deterministic |
