# Strategy Spec — EMA9 / VWAP Trend + RSI Reversion + MSB (TSS)

**Status:** Draft v1.2 · **Market:** MEXC USDT-M futures · **Universe:** TSS top-50 movers pool (exclusions §1.1)
**Source:** user method 02 — trend from EMA9 crossing VWAP; entry on RSI reversion with price crossing EMA9.
**Role in TSS:** state-only signal module. Emits events; Signal Agent decides the next move.

**v1.1 changes:** trend on 1h · entry on 15m or 5m, whichever prints the market structure break (MSB) first · 5m StochRSI K > D confirmation · universe = top-50 pool minus BTC/ETH/BNB and stock/ETF contracts · own 300 USDT account.
**v1.2 changes:** trend VWAP = rolling 24h (confirmed) · StochRSI confirmation applies to **5m entries only**; 15m entries do not check it.

**Core idea:** Trade only in the direction 1h EMA9 last crossed VWAP. Inside that trend, wait for a pullback that pushes RSI to oversold (long) / overbought (short). Price reclaims EMA9, then breaks the pullback's structure on 15m or 5m. 5m entries also need StochRSI confirmation.

---

## 1. Parameters (all configurable)

| Key | Default | Notes |
|---|---|---|
| `trend_tf` | `1h` | EMA9 vs VWAP. Confirmed |
| `trend_vwap` | rolling 24h | VWAP over last 24 × 1h bars. Confirmed |
| `entry_tfs` | `15m`, `5m` | Both evaluated; first MSB wins. Confirmed |
| `tf_priority` | `15m` | Tie on the same 15m close → use 15m |
| `ema_len` | 9 | EMA of close, per entry TF |
| `rsi_len` | 14 | Wilder, per entry TF |
| `rsi_os` / `rsi_ob` | 30 / 70 | Dip / spike thresholds |
| `rsi_window` | 10 bars | Reclaim must happen within 10 bars of the dip |
| `msb_pivot_lr` | 2 / 2 | Confirmed swing pivots per entry TF |
| `msb_window` | 6 bars | MSB must happen within 6 bars of the EMA9 reclaim |
| `stoch_rsi` | 14 / 14 / 3 / 3 | RSI len / stoch len / K smooth / D smooth, on `5m` |
| `stoch_confirm_tfs` | `5m` | Long: K > D · Short: K < D. 15m entries skip. Confirmed |
| `atr_len` | 14 | Wilder, on the entry TF used |
| `sl_min_atr` | 0.5 | Stop distance floor |
| `sl_max_atr` | 2.0 | Wider → skip `WIDE_STOP` |
| `tp_r` | 2.0 | Fixed target in R |
| `be_trigger_r` | 1.0 | |
| `be_buffer` | round-trip fees + 1 tick | |
| `rsi_ob_exit` | false | true = also exit long when entry-TF RSI crosses down through 70 (short mirror) |
| `risk_pct` | 1.0 % | Of start-of-day equity |
| `daily_loss_pct` | 3.0 % | Realized |
| `start_capital` | 300 USDT | Own paper account. Confirmed |
| `account_mode` | `separate` | |
| `max_leverage` | 10× | |
| `max_concurrent` | 1 | |

All calculations use **closed candles only**.

### 1.1 Universe

| Rule | Value |
|---|---|
| Source | TSS top-50 movers pool (≥ 1.5 % 15m change, RVOL ≥ 1.5×, $1M 24h turnover, $500k OI) |
| Excluded symbols | `BTC_USDT`, `ETH_USDT`, `BNB_USDT` |
| Excluded categories | Stock and ETF contracts |
| Config | `config/excluded_symbols.txt` (manual) + category filter. Category field in MEXC contract detail **not verified** |
| Pool exit | Cancels DIP/RECLAIMED states; open position still managed |
| Warm-up on pool entry | Load ≥ 100 × 1h, 200 × 15m, 300 × 5m via REST |

---

## 2. Trend (`1h`)

| State | Condition (last closed 1h bar) |
|---|---|
| **BULL** | EMA9 > VWAP₂₄ₕ (since last cross up) |
| **BEAR** | EMA9 < VWAP₂₄ₕ (since last cross down) |
| **NONE** | Warm-up (< 24 × 1h bars), or EMA9 = VWAP |

```
VWAP₂₄ₕ = Σ(TP·v) / Σv   over the last 24 closed 1h bars,  TP = (H+L+C)/3
```

- Cross = state change → `TREND_FLIP`.
- 1h state read only from bars closed before the entry bar closes (no lookahead).
- Rolling window avoids the 00:00 UTC reset problem: a daily-reset VWAP on 1h has 1 bar at 01:00 and causes false trend flips.

---

## 3. Entry (state machine per entry TF)

Run independently on `15m` and `5m`. **Long** (short = mirror):

| Step | Condition on closed entry-TF bar | State |
|---|---|---|
| 1 | Trend = BULL **and** RSI ≤ 30 | IDLE → **DIP**. Record `dip_low`; `msb_level` = last confirmed pivot high before the dip bar |
| 2 | New low below `dip_low` while in DIP | Update `dip_low` (stay DIP) |
| 3 | `close > EMA9` **and** `close[−1] ≤ EMA9[−1]` **and** RSI > 30, within `rsi_window` of the dip | DIP → **RECLAIMED** |
| 4 | `close > msb_level` (MSB) **and** `close > EMA9`, within `msb_window` of reclaim | RECLAIMED → **TRIGGER** |
| 5 | **15m:** no extra check → ENTRY · **5m:** StochRSI K > D on the same closed 5m bar → ENTRY, else wait while the step-4 window is open | TRIGGER → **ENTRY** |

- Steps 3 and 4 may happen on the same bar.
- **Fill:** next 5m bar open (a 15m signal fills at the next 5m open = next 15m open).
- **TF selection:** whichever TF reaches ENTRY first. Same-time tie → `tf_priority` (15m).
- After any entry, **both** TF machines reset to IDLE (same pullback, no second entry).
- **Resets to IDLE:** trend flip · window expiry · new RSI dip after RECLAIMED → back to DIP with new `dip_low` · symbol leaves pool.

**Short:** BEAR, RSI ≥ 70 → SPIKE, record `spike_high`, `msb_level` = last confirmed pivot low; reclaim = close crosses below EMA9 with RSI < 70; MSB = close < `msb_level`; 5m entries need StochRSI K < D.

Note: RSI ≤ 30 on 15m/5m inside a 1h BULL regime is uncommon → low trade count at default. Backtest grid (§7) tests 35 / 40.

---

## 4. Stop, target, exits

```
# Long. Short = mirror. ATR from the entry TF that fired.
SL_raw  = dip_low − tick
dist    = entry − SL_raw
if dist < 0.5 × ATR14 → SL = entry − 0.5 × ATR14
if dist > 2.0 × ATR14 → skip WIDE_STOP
TP      = entry + tp_r × (entry − SL)
```

| Rule | Behaviour |
|---|---|
| TP | Close 100 % at TP |
| Breakeven | At +1R → SL = entry ± `be_buffer` |
| Trend-flip exit | 1h EMA9 crosses VWAP₂₄ₕ against position → exit at next 5m open |
| RSI exit (optional) | `rsi_ob_exit = true` → exit on entry-TF RSI cross down through 70 |
| SL fill | At SL; bar opens beyond SL → at open |
| SL + TP same bar | SL first |

Exits monitored on 5m bars regardless of entry TF.

### Position sizing
```
risk_usd = start_of_day_equity × risk_pct              # $300 → $3.00
qty      = risk_usd / (|entry − SL| + round-trip fee per unit price)
lev_req  = qty × entry / equity
skip if lev_req > max_leverage or qty < MEXC min contract size
```

---

## 5. Account rules (UTC day, own account)

| Rule | Behaviour |
|---|---|
| Daily loss cap | Realized ≤ −3 % ($9.00 at $300) → no new entries until 00:00 UTC |
| Open positions at halt | Run to normal exit |
| Concurrency | Max `max_concurrent` |

### Overlap with VWAP / EMA11 / ADX module

| | VWAP_EMA_ADX | EMA9_VWAP_RSI |
|---|---|---|
| Trend | EMA11 vs daily VWAP + ADX/DI (15m) | EMA9 vs rolling-24h VWAP (1h) |
| Entry | Fresh close beyond EMA11 (5m) | RSI dip → EMA9 reclaim → MSB (15m/5m); 5m adds StochRSI |
| Stop | 1 × ATR | Pullback extreme, 0.5–2 ATR |
| Exit | Close back through EMA11 | 2R / 1h trend flip |
| Universe | Fee-free list | Top-50 pool (excl.) |
| Day rules | Stop after first win, −4 % | −3 % only |

---

## 6. Events emitted

| Event | Payload |
|---|---|
| `TREND_FLIP` | symbol, tf=1h, state, ema9, vwap24h |
| `RSI_DIP` / `RSI_SPIKE` | symbol, tf, rsi, dip_low/spike_high, msb_level |
| `EMA_RECLAIMED` | symbol, tf, close, ema9 |
| `MSB` | symbol, tf, msb_level, close |
| `STOCH_WAIT` | symbol, tf=5m, k, d |
| `ENTRY_LONG` / `ENTRY_SHORT` | symbol, entry_tf, stoch_checked, entry, sl, tp, qty, notional, lev_req, risk_usd |
| `SL_TO_BE` | symbol, new_sl |
| `TP_HIT` | symbol, price, pnl, fees, r_multiple |
| `EXIT_TREND_FLIP` / `EXIT_RSI` | symbol, price, pnl, fees, r_multiple |
| `SL_HIT` | symbol, price, pnl, fees, r_multiple |
| `SETUP_RESET` | symbol, tf, reason (`WINDOW`, `TREND_FLIP`, `NEW_DIP`, `POOL_EXIT`) |
| `ENTRY_SKIPPED` | symbol, reason (`WIDE_STOP`, leverage, min size, concurrency) |
| `DAILY_HALT` | reason `LOSS_CAP`, day_pnl |
| `DAY_RESET` | start_of_day_equity |

All events carry `module = EMA9_VWAP_RSI` and `account_id`.

---

## 7. Backtest harness

- Replay MEXC `Min5` + `Min15` + `Min60`; no lookahead on higher TFs.
- Universe replay: rebuild top-50 pool per 15m step; apply §1.1 exclusions.
- Fees: per-symbol; slippage default 1 tick.
- **Grid:** `rsi_os` {30, 35, 40} · `entry_tfs` {15m only, 5m only, both} · 5m StochRSI on/off · `tp_r` {1.5, 2, 3}.
- Pick parameters in-sample, validate on a later out-of-sample period (walk-forward). Report both.
- Report: trades/day, win rate, PF, avg R, max DD, exit-reason mix, **split by entry TF used**.

---

## 8. Acceptance tests

1. No long while 1h trend = BEAR/NONE; no short while BULL/NONE.
2. VWAP₂₄ₕ uses exactly the last 24 closed 1h bars; no reset at 00:00 UTC.
3. No entry without RSI dip → EMA9 reclaim → MSB, in that order (3 and 4 may share a bar).
4. MSB = close above last confirmed pivot high before the dip (pivot needs 2 right bars closed).
5. 5m entry blocked while 5m K ≤ D (long); 15m entry never checks StochRSI.
6. First TF to reach ENTRY wins; same-time tie → 15m.
7. After entry, both TF machines reset; no second entry on the same pullback.
8. Stop clamped to ≥ 0.5 ATR; > 2 ATR → `WIDE_STOP`.
9. 1h trend flip exits at next 5m open.
10. BTC/ETH/BNB and stock/ETF contracts never enter.
11. EMA/RSI/StochRSI match TradingView (±0.1 %).
12. After −3 % realized: zero new entries; open position managed.
13. Same-bar SL + TP resolves to SL.

---

## 9. Deviations / additions

| Method | TSS version | Why |
|---|---|---|
| "RSI reversion" | RSI ≤ 30, then back above 30 on EMA9 reclaim | Deterministic definition |
| "Price crossing EMA9" | Fresh close across EMA9 | Closed bars only |
| "15m or 5m depending on MSB" | Both TFs run; first MSB wins; 5m adds StochRSI | Deterministic TF selection |
| "EMA9 crossing VWAP" on 1h | Rolling 24h VWAP | Daily-reset VWAP breaks on 1h |
| — | Stop, 2R target, BE, trend-flip exit | Not specified in method |
