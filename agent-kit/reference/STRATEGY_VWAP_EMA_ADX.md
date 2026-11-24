# Strategy Spec — VWAP / EMA11 / ADX (TSS)

**Status:** Draft v1 · **Market:** MEXC USDT-M futures · **Universe:** manual fee-free list
**Role in TSS:** state-only signal module. Emits events; Signal Agent decides the next move.

---

## 1. Parameters (all configurable)

| Key | Default | Notes |
|---|---|---|
| `trend_tf` | `15m` | Trend filter timeframe |
| `entry_tf` | `5m` | Entry/exit timeframe |
| `ema_len` | 11 | EMA of close |
| `vwap_anchor` | 00:00 UTC | Daily reset, typical price (H+L+C)/3 × volume |
| `atr_len` | 14 | Wilder ATR (default) |
| `atr_mult` | 1.0 | SL = entry ± 1 × ATR(14) on `entry_tf` |
| `adx_len` / `di_len` | 14 / 14 | Wilder ADX, +DI, −DI |
| `adx_min_trend` | 20 | Min ADX on `trend_tf` |
| `adx_min_entry` | 20 | Min ADX on `entry_tf` |
| `be_trigger_r` | 0.5 | Move SL to entry after 50% of stop distance in profit |
| `risk_pct` | 1.0 % | Of start-of-day equity per trade |
| `daily_loss_pct` | 4.0 % | Of start-of-day equity, realized |
| `start_capital` | 300 USDT | Paper account |
| `max_leverage` | 10× | Skip trade if required leverage exceeds |
| `max_concurrent` | 1 | Open positions across account |
| `symbols_file` | `config/fee_free_symbols.txt` | Manual list, one symbol per line |

All calculations use **closed candles only**.

---

## 2. Indicators

Computed per symbol on both `trend_tf` and `entry_tf`:
- **VWAP**: Σ(TP × vol) / Σ(vol) since 00:00 UTC.
- **EMA11**: of close.
- **ATR14**: Wilder.
- **ADX14, +DI14, −DI14**: Wilder.

---

## 3. Trend filter (15m)

| Bias | Conditions (last closed 15m bar) |
|---|---|
| **BULL** | EMA11 > VWAP **and** +DI > −DI **and** ADX ≥ `adx_min_trend` |
| **BEAR** | EMA11 < VWAP **and** −DI > +DI **and** ADX ≥ `adx_min_trend` |
| **NEUTRAL** | Anything else → no new entries |

---

## 4. Entry (5m)

**Long** — all true on the closed 5m bar `t`:
1. 15m bias = BULL
2. 5m state armed long: 5m EMA11 crossed above 5m VWAP and has stayed above
3. 5m close[t] > EMA11[t] **and** close[t−1] ≤ EMA11[t−1] (fresh close above EMA)
   - Exception: on the arming bar itself, close > EMA11 is sufficient
4. 5m ADX ≥ `adx_min_entry`
5. Account gates pass (§6)

**Short** — exact mirror (BEAR bias, EMA11 crossed below VWAP, fresh close below EMA11).

Arm resets when 5m EMA11 crosses back to the other side of VWAP.

**Fill:** next 5m bar open.

---

## 5. Trade management

| Rule | Long (short = mirror) |
|---|---|
| Initial SL | `entry − atr_mult × ATR14(5m)` at signal bar |
| Breakeven | When high ≥ `entry + be_trigger_r × (entry − SL)` → SL = entry |
| Signal exit | 5m close < EMA11 → exit at next bar open |
| SL fill | At SL price; if bar opens beyond SL → at open |
| SL + exit same bar | Assume SL hit first |

### Position sizing
```
risk_usd = start_of_day_equity × risk_pct            # $300 → $3.00
qty      = risk_usd / |entry − SL|
notional = qty × entry
lev_req  = notional / equity
skip if lev_req > max_leverage or qty < MEXC min contract size
```

---

## 6. Account rules (UTC day, whole account)

| Rule | Behaviour |
|---|---|
| First win | Realized PnL > 0 on a closed trade → no new entries until 00:00 UTC |
| Breakeven exit | PnL = 0 → **not** a win, trading continues |
| Daily loss cap | Realized day PnL ≤ −4% of start-of-day equity ($12 at $300) → no new entries until 00:00 UTC |
| Open positions at halt | Allowed to run to normal SL/exit |
| Concurrency | Max `max_concurrent` open positions |

---

## 7. Events emitted

| Event | Payload |
|---|---|
| `BIAS_CHANGED` | symbol, tf=15m, bias, adx, +di, −di |
| `ARMED_LONG` / `ARMED_SHORT` | symbol, ts |
| `ENTRY_LONG` / `ENTRY_SHORT` | symbol, entry, sl, qty, notional, lev_req, risk_usd |
| `SL_TO_BE` | symbol, new_sl |
| `EXIT_SIGNAL` | symbol, price, pnl, r_multiple |
| `SL_HIT` | symbol, price, pnl, r_multiple |
| `ENTRY_SKIPPED` | symbol, reason (leverage, min size, gate, concurrency) |
| `DAILY_HALT` | reason (`FIRST_WIN` / `LOSS_CAP`), day_pnl |
| `DAY_RESET` | start_of_day_equity |

---

## 8. Backtest harness

- Replay MEXC 5m + 15m klines; 15m bias read only from bars fully closed before the 5m bar closes (no lookahead).
- Fees: 0 (fee-free list); slippage configurable (default 0).
- Report: trades, win rate, profit factor, avg R, max drawdown, days halted by FIRST_WIN vs LOSS_CAP, equity curve.
- Compare with/without ADX filter.

---

## 9. Acceptance tests

1. VWAP resets exactly at 00:00 UTC.
2. EMA/ATR/ADX match TradingView values on a reference dataset (±0.1%).
3. No entry when 15m bias is NEUTRAL or opposite.
4. SL moves to entry exactly once, at 0.5R.
5. After first win, zero new entries until next UTC day.
6. After −4% realized, zero new entries; open position still managed.
7. Same-bar SL + exit resolves to SL.
8. Trade skipped and logged when `lev_req > max_leverage`.
