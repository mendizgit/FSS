# Strategy Spec — Session Range Sweep (TSS)

**Status:** Draft v1.1 · **Market:** MEXC USDT-M futures · **Universe:** TSS top-50 movers pool (exclusions §1.1)
**Source:** user method 01 — mark the 02:00–06:00 New York candle, next 4h candle sweeps its low and closes above its high, enter on first retest of the lower half. Short = mirror.
**Closest known model:** Candle Range Theory (CRT). Difference: CRT's candle 2 closes back *inside* the range; here candle 2 closes *through the opposite side* (displacement).
**Role in TSS:** state-only signal module. Emits events; Signal Agent decides the next move.

**v1.1 changes:** `session_tz` = New York (confirmed) · N = next 4h candle (confirmed) · universe = TSS top-50 pool minus BTC/ETH/BNB and stock/ETF contracts · own 300 USDT account (confirmed).

**Core idea:** R (02:00–06:00 NY) sets a range. N (06:00–10:00 NY) takes the liquidity under R's low, then closes above R's high. The first pullback into R's lower half is the long entry. Invalidation = N's sweep low.

---

## 1. Parameters (all configurable)

| Key | Default | Notes |
|---|---|---|
| `session_tz` | `America/New_York` | DST-aware. Confirmed |
| `range_start` | 02:00 | NY time |
| `candle_len` | 4h | R = 02:00–06:00, N = 06:00–10:00 NY. Confirmed |
| `build_tf` | `1h` | R and N aggregated from `Min60`. MEXC native 4h boundaries never match these windows |
| `exec_tf` | `1m` | Retest, fill, SL, TP detection |
| `sweep_min` | 1 tick | `low_N ≤ L_R − tick` |
| `close_rule` | `close_N > H_R` | Strict |
| `entry_level` | 0.50 | Fraction of range from the swept side. 0.50 = first touch of the lower half |
| `sl_ref` | `sweep_extreme` | SL beyond N's sweep wick. Alt: `range_extreme` (beyond L_R) |
| `sl_buffer_atr` | 0.10 | × ATR14(1h), plus 1 tick |
| `tp1` | `high_N` | N's high, 1 tick in front |
| `tp2` | `H_R + 1.0 × range` | Measured move, runner only |
| `runner_mode` | false | false = close 100 % at TP1 |
| `min_rr` | 1.0 | Entry→TP1 vs entry→SL, after fees. Addition |
| `min_range_pct` | 0.30 % | Skip ranges < 0.30 % of price. Addition |
| `arm_expiry` | 23:59 NY | Same day as N. Unfilled → cancel |
| `max_hold` | 24h | Time exit at market. Addition |
| `be_trigger_r` | 1.0 | Or TP1 hit |
| `be_buffer` | round-trip fees + 1 tick | |
| `risk_pct` | 1.0 % | Of start-of-day equity |
| `daily_loss_pct` | 3.0 % | Realized |
| `setups_per_day` | 1 per symbol | First retest only, no re-entry after SL |
| `start_capital` | 300 USDT | Own paper account. Confirmed |
| `account_mode` | `separate` | Own balance, P&L, halts, concurrency |
| `max_leverage` | 10× | |
| `max_concurrent` | 1 | |

All calculations use **closed candles only**.

### 1.1 Universe

| Rule | Value |
|---|---|
| Source | TSS top-50 movers pool (≥ 1.5 % 15m change, RVOL ≥ 1.5×, $1M 24h turnover, $500k OI) |
| Excluded symbols | `BTC_USDT`, `ETH_USDT`, `BNB_USDT` |
| Excluded categories | Stock and ETF contracts |
| Config | `config/excluded_symbols.txt` (manual) + category filter |
| Category detection | Check whether MEXC contract detail exposes a category/type field. If not, maintain stock/ETF symbols manually. **Not verified** |
| Fees | Per-symbol contract fees (pool includes fee-paying symbols) |

**Pool membership for this module:** a symbol qualifies if it was in the pool at **any** 15m step during R or N (8h window). Evaluated once at N close. Pool exit after arming does **not** cancel the arm (the setup is daily, not momentum-based).

Note: the main TSS pool still tracks BTC/ETH; exclusions apply to this module only.

### 1.2 Window timing in UTC

| Period | R (UTC) | N (UTC) | Setup known |
|---|---|---|---|
| EST (UTC−5), Nov → Mar | 07:00–11:00 | 11:00–15:00 | 15:00 |
| EDT (UTC−4), Mar → Nov | 06:00–10:00 | 10:00–14:00 | 14:00 |

N contains the US cash open (09:30 NY = 14:30 UTC in EST).

---

## 2. Setup detection (at N close)

**Long:**
1. R from 1h bars in `[02:00, 06:00)` NY → `H_R`, `L_R`, `range = H_R − L_R`.
2. N from 1h bars in `[06:00, 10:00)` NY → `high_N`, `low_N`, `close_N`.
3. Sweep: `low_N ≤ L_R − tick`.
4. Close-through: `close_N > H_R`.
5. `range ≥ min_range_pct × close_N`.
6. All 8 hourly bars present, else `DATA_GAP`.
7. Symbol passes §1.1.

**Short (mirror):** `high_N ≥ H_R + tick` and `close_N < L_R`.

N sweeping both sides is allowed; the close decides the side.
N sweeping but closing back inside R = CRT, **not** this setup → `NO_SETUP`.

---

## 3. Levels

```
# Long (d = +1). Short: d = −1, swap H/L roles.
entry = L_R + entry_level × range                     # limit buy at 50 %
SL    = low_N − (sl_buffer_atr × ATR14(1h) + tick)
TP1   = high_N − tick
TP2   = H_R + 1.0 × range − tick                       # runner only
```

**Example (long):** L_R 100, H_R 104 → entry 102. N: low 99.20, high 106, close 105. ATR14(1h) 1.0 → SL 99.10 − tick. TP1 106 − tick.
Risk ≈ 2.90, reward ≈ 4.00 → RR ≈ 1.38 (before fees).

**Validity (skip with reason):** RR < `min_rr` → `LOW_RR` · range too small → `SMALL_RANGE`.

---

## 4. Order lifecycle

| State | Transition |
|---|---|
| IDLE → ARMED | At N close: place limit at `entry` |
| ARMED → OPEN | First `exec_tf` bar with `low ≤ entry` (long). Fill at entry; bar opens below entry → fill at open |
| ARMED → CANCELLED | `arm_expiry` · price ≥ TP2 before fill (`RAN_AWAY`) · bar opens beyond SL (`GAPPED`) · daily halt |
| OPEN → CLOSED | TP / SL / BE / `max_hold` |

- **First retest only:** one fill per setup. SL hit → setup done for the day.
- Fill bar also reaches SL → assume SL hit.

---

## 5. Sizing & management

```
risk_usd = start_of_day_equity × risk_pct               # $300 → $3.00
qty      = risk_usd / (|entry − SL| + round-trip fee per unit price)
lev_req  = qty × entry / equity
skip if lev_req > max_leverage or qty < MEXC min contract size
```

| Rule | Behaviour |
|---|---|
| Beginner (`runner_mode=false`) | Close 100 % at TP1 |
| Runner (`runner_mode=true`) | 50 % at TP1, 50 % to TP2 |
| Breakeven | At +1R or TP1 → SL = entry ± `be_buffer` |
| Stop moves | Toward profit only |
| SL + TP same bar | SL first |
| `max_hold` reached | Exit at next `exec_tf` open → `TIME_EXIT` |

---

## 6. Account rules (UTC day, own account)

| Rule | Behaviour |
|---|---|
| Daily loss cap | Realized ≤ −3 % ($9.00 at $300) → no new arms until 00:00 UTC |
| Open positions at halt | Run to normal exit |
| Concurrency | Max `max_concurrent`. Several symbols can arm at N close; first fill takes the slot, others stay armed and fill only when the slot frees |

Note: setups appear at one fixed time per day → expect ≤ 1 trade/day per symbol.

---

## 7. Events emitted

| Event | Payload |
|---|---|
| `RANGE_MARKED` | symbol, H_R, L_R, range, window_utc |
| `SWEEP_CONFIRMED` | symbol, side, low_N/high_N, close_N |
| `NO_SETUP` | symbol, reason (`NO_SWEEP`, `NO_CLOSE_THROUGH`, `SMALL_RANGE`, `DATA_GAP`, `EXCLUDED`) |
| `ARMED_LONG` / `ARMED_SHORT` | symbol, entry, sl, tp1, tp2, rr, expiry |
| `ARM_CANCELLED` | symbol, reason (`EXPIRED`, `RAN_AWAY`, `GAPPED`, `HALT`) |
| `ENTRY_LONG` / `ENTRY_SHORT` | symbol, entry, sl, qty, notional, lev_req, risk_usd |
| `TP1_HIT` / `TP2_HIT` | symbol, price, pnl, fees, r_multiple |
| `SL_TO_BE` | symbol, new_sl |
| `SL_HIT` / `TIME_EXIT` | symbol, price, pnl, fees, r_multiple |
| `ENTRY_SKIPPED` | symbol, reason (`LOW_RR`, leverage, min size, concurrency) |
| `DAILY_HALT` | reason `LOSS_CAP`, day_pnl |
| `DAY_RESET` | start_of_day_equity |

All events carry `module = SESSION_RANGE_SWEEP` and `account_id`.

---

## 8. Backtest harness

- `Min60` for R/N, `Min1` for fills/exits. Convert windows with `zoneinfo`; no hard-coded offsets.
- Include DST switch days: **2026-03-08**, **2026-11-01** (US).
- Universe replay: rebuild top-50 pool per 15m step from klines (OI floor not reconstructable → document); apply §1.1 exclusions.
- Fees: per-symbol contract fees; slippage default 1 tick on stops, 0 on limit fills.
- Report: setups/month, **fill rate** (% of setups that retested), win rate, PF, avg R, max DD, equity curve.
- **Break down by:** side · `entry_level` 0.50 / 0.618 / 0.75 · `sl_ref` · weekday · fee-free vs fee-paying.
- Key question: does a deeper entry (better RR, lower fill rate) improve expectancy?

---

## 9. Acceptance tests

1. R/N windows map to correct UTC hours on both sides of each DST switch.
2. Sweep + close back inside R → `NO_SETUP`.
3. Close-through without sweep → `NO_SETUP`.
4. Entry/SL/TP match §3 to the tick on a fixture.
5. Only the first retest fills; no re-entry after SL the same day.
6. Price ≥ TP2 before fill → `RAN_AWAY` cancel.
7. Fill bar reaching SL → SL hit.
8. Unfilled arm cancels at `arm_expiry`.
9. BTC/ETH/BNB and stock/ETF contracts never arm.
10. Symbol in pool at any 15m step of R/N qualifies; never in pool → not evaluated.
11. After −3 % realized: zero new arms; open position still managed.
12. This module's halts never block other modules.

---

## 10. Deviations / additions

| Method | TSS version | Why |
|---|---|---|
| "2 AM to 6 AM candle" | 4h built from 1h bars in NY time | MEXC 4h klines don't align to these windows |
| "Wait for first retest of lower half" | Limit at 50 % of R, first touch only | First touch = first entry into lower half |
| — | SL beyond sweep wick, TP1 = N high | Not specified in method; needed for deterministic rules |
| — | `min_rr`, `min_range_pct`, BE, `max_hold`, `arm_expiry` | Deterministic, risk control |
