# Strategy Spec — VWAP 2.618σ Bands + ATR Levels + Volume Profile + OI Gate (TSS)

**Status:** Draft v1.2 · **Market:** MEXC USDT-M futures · **Universe:** TSS top-50 movers pool (exclusions §1.1)
**Source:** user method 03 — VWAP standard-deviation band touches at 2.618, levels, volume profile to find above-average buy/sell volume.
**Role in TSS:** state-only signal module. Emits events; Signal Agent decides the next move.

**v1.1 changes:** side logic = `demand` (buyers step in → long) · session volume profile only · OI confirmation · universe exclusions · own 300 USDT account.
**v1.2 changes:** pivots **removed** · daily ATR levels (previous daily close anchor) as level confluence · ATR reversal as entry trigger · ATR trailing stop · OI = tiered factor gate (z-score) · OI from forward recording only.

**Core idea:** Price at ±2.618σ from session VWAP **and** at a daily ATR level is stretched into a known extension. Fade it back toward VWAP only when price reverses by a fraction of ATR, the session volume profile shows above-average buy (long) / sell (short) volume at the extreme, and OI rises — new positions opening on the signal side.

---

## 1. Parameters (all configurable)

| Key | Default | Notes |
|---|---|---|
| `entry_tf` | `5m` | Bands, touch, trigger, management |
| `vwap_anchor` | 00:00 UTC | Daily reset |
| `vwap_warmup_bars` | 12 | No setups in first 1h after reset (σ unstable). Addition |
| `band_k` | 2.618 | Signal band |
| `tp1_k` | 1.0 | TP1 = ±1σ band |
| `tp2` | VWAP | TP2 = VWAP |
| **ATR levels (A)** | | |
| `lvl_anchor` | previous daily close | `Day1` close before current UTC day. Confirmed |
| `lvl_atr_len` | 14 | Wilder ATR on `Day1`, ending previous day |
| `lvl_mults` | 0.236, 0.382, 0.618, 1.0, 1.236, 1.618 | Long uses `PDC − m × ATR_d`; short uses `PDC + m × ATR_d` |
| `lvl_tol_atr` | 0.25 | Extreme within 0.25 × ATR14(5m) of a level |
| **ATR trigger (B)** | | |
| `rev_atr` | 0.5 | Close ≥ extreme + 0.5 × ATR14(5m) (long) |
| `trigger_window` | 6 bars | Trigger within 6 bars of the extreme bar |
| **ATR stop & trail (C)** | | |
| `sl_buffer_atr` | 0.25 | Initial SL beyond extreme |
| `trail_start` | `TP1` | Trail starts after TP1 hit |
| `trail_atr` | 1.0 | Chandelier: highest high since TP1 − 1.0 × ATR14(5m) |
| **Volume profile** | | |
| `vp_tf` | `1m` | Profile resolution |
| `vp_bin_pct` | 0.10 % | Bin height = 0.10 % of session open price (≥ 1 tick) |
| `vp_zone_bins` | ±2 | Zone = extreme bin ± 2 bins |
| `vp_min_bins` | 20 | Min non-empty session bins before evaluating |
| `side_mult` | 1.5 | Zone side volume ≥ 1.5 × session average |
| `vp_split` | `clv` | `clv` (kline approx) or `trades` (trade stream) |
| **OI gate** | | |
| `oi_gate` | true | Tiered factor gate (§3.5) |
| `oi_window` | 6 bars | ΔOI over the 30 min ending at trigger close |
| `oi_ref_len` | 24h | Reference distribution of rolling 30-min ΔOI |
| `oi_min_history` | 6h | Less → `OI_NA` → blocked |
| `oi_z_weak` / `oi_z_strong` | 0.5 / 1.5 | Tier thresholds |
| `oi_size_weak` | 0.5 | Risk factor for `OI_WEAK` |
| `oi_z_extreme` | 3.0 | Tag only (`OI_EXTREME`, crowding risk) |
| `oi_poll` | 1 min | Snapshot interval |
| **Other** | | |
| `atr_len` | 14 | Wilder, `entry_tf` |
| `min_rr` | 1.0 | Entry→TP1, after fees |
| `tp1_close_pct` | 50 % | Rest trails / TP2 |
| `max_attempts_side` | 2 | Per symbol per session |
| `trend_guard` | off | on = skip if ADX14(15m) ≥ 30 with DI against the trade. Addition |
| `risk_pct` | 1.0 % | Of start-of-day equity, × OI factor |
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
| Pool exit | Cancels open setups; open position managed |
| Warm-up on pool entry | Session-to-date `Min1` + `Min5`, ≥ 20 × `Day1` via REST |

---

## 2. VWAP, bands, ATR levels

```
TP    = (H + L + C) / 3
VWAP  = Σ(TP·v) / Σv                                  # since 00:00 UTC
σ     = sqrt( max(0, Σ(TP²·v) / Σv − VWAP²) )
U_k   = VWAP + k·σ        L_k = VWAP − k·σ

PDC     = close of previous Day1 candle
ATR_d   = ATR14(Day1), ending previous day
DN_m    = PDC − m × ATR_d        UP_m = PDC + m × ATR_d     m ∈ lvl_mults
```

- Bands: `±2.618σ` signal, `±1σ` TP1, `VWAP` TP2. Verify against TradingView VWAP ("Standard Deviation" band mode).
- ATR levels fixed for the whole UTC day; recomputed at 00:00 UTC.
- Verify MEXC `Day1` candles close at 00:00 UTC.

---

## 3. Volume profile & OI

### 3.1 Build
- Session profile since 00:00 UTC from `vp_tf` bars **closed up to the trigger bar** (no lookahead).
- `bin = max(tick, vp_bin_pct × session_open)`; `bin_idx = floor(price / bin)`.
- Each bar's volume spread evenly over the bins its `[low, high]` covers.

### 3.2 Buy / sell split
| `vp_split` | Method | Use |
|---|---|---|
| `clv` | `buy = v × (C − L)/(H − L)`, `sell = v − buy`; `H = L` → 50/50 | Backtest + live fallback |
| `trades` | Taker side from futures `sub.deal` stream, aggregated per bin | Forward only. **Verify field names in MEXC API docs** |

### 3.3 Side logic (demand)
| Setup | Needs |
|---|---|
| Long at lower band | `BUY_HEAVY` — buyers stepped in at the low |
| Short at upper band | `SELL_HEAVY` — sellers stepped in at the high |

### 3.4 Volume condition (session profile)
```
zone        = extreme bin ± vp_zone_bins
BUY_HEAVY   = mean(buy_vol over zone bins) ≥ side_mult × mean(buy_vol over non-empty session bins)
SELL_HEAVY  = same with sell_vol
HVN (tag)   = zone total volume ≥ 1.5 × avg bin total volume
```

**Known issue:** price at 2.618σ is rarely visited, so zone bins often hold *less* volume than the session average. Expect `VP_FAIL` on many touches. Backtest logs every touch with its ratio so `side_mult` can be set from data.

### 3.5 OI factor gate

**Measure** (at trigger bar close):
```
ΔOI%   = (OI[trigger close] − OI[trigger close − 30 min]) / OI[trigger close − 30 min]
ref    = all rolling 30-min ΔOI% for this symbol over the last 24h (1-min steps)
z      = (ΔOI% − mean(ref)) / std(ref)
```

**Tiers** (same for long and short — rising OI = new positions on the signal side, confirmed by `BUY_HEAVY` / `SELL_HEAVY`):

| Tier | Condition | Action | Risk |
|---|---|---|---|
| `OI_FAIL` | ΔOI% ≤ 0 **or** z < 0.5 | Block | — |
| `OI_WEAK` | ΔOI% > 0 **and** 0.5 ≤ z < 1.5 | Enter | 0.5 × `risk_pct` = 0.5 % |
| `OI_STRONG` | ΔOI% > 0 **and** z ≥ 1.5 | Enter | 1.0 × `risk_pct` = 1.0 % |
| `OI_NA` | < 6h OI history for the symbol | Block | — |
| `OI_EXTREME` (tag) | z ≥ 3.0 | Tag only, tier unchanged | — |

Why z-score: a fixed % threshold means different things for a thin new listing vs a liquid alt; z adapts per symbol.

**OI data (forward recording only — confirmed):**
- Source: MEXC futures ticker field `holdVol` (open interest, contracts).
- Record **all** USDT-M contracts every 1 min (not only pool members), so a symbol entering the pool already has history. Check whether the ticker endpoint returns all contracts in one call. **Not verified.**
- Table: `oi_1m(symbol, ts, hold_vol)`. Retention ≥ 7 days.
- Backtest runs with `oi_gate = off` (risk factor = 1.0) and logs `OI_NA`. OI gate validated by forward paper testing only.

---

## 4. Setup detection (long; short = mirror)

| Step | Condition (closed 5m bars) | State |
|---|---|---|
| 1 | Session bars ≥ `vwap_warmup_bars`; profile ≥ `vp_min_bins` | — |
| 2 | **Touch:** `low ≤ L_2.618` | IDLE → **TOUCHED**. `ext` = low, `ext_bar` = bar |
| 3 | New low < `ext` | Update `ext`, `ext_bar` |
| 4 | **Confluence (A):** `|ext − DN_m| ≤ lvl_tol_atr × ATR14` for some m | TOUCHED → **ARMED** (record `level_m`). Lost after ext update → back to TOUCHED |
| 5 | **Trigger (B):** `close ≥ ext + rev_atr × ATR14`, within `trigger_window` of `ext_bar` | ARMED → **TRIGGER** |
| 6 | **Volume:** `BUY_HEAVY` at zone around `ext` | else `VP_FAIL` → IDLE |
| 7 | **OI gate:** tier ≠ `OI_FAIL` / `OI_NA` | else blocked → IDLE |
| 8 | `trend_guard` (if on); attempts < `max_attempts_side` | → **ENTRY** |

- **Reset to IDLE:** `trigger_window` expires without trigger · price closes back above `L_1.0` without trigger · pool exit · session reset at 00:00 UTC.
- Each TRIGGER counts as one attempt, pass or fail.

**Short:** `high ≥ U_2.618`, `ext` = high, confluence with `UP_m`, trigger `close ≤ ext − 0.5 × ATR14`, `SELL_HEAVY`, OI gate.

---

## 5. Entry, stop, targets, trailing (C)

```
# Long. Short = mirror. Band values frozen at trigger bar.
entry  = open of next 5m bar                   # market
SL     = ext − 0.25 × ATR14 − tick
TP1    = L_1.0 (VWAP − 1σ) at trigger          # close 50 %
TP2    = VWAP at trigger                       # final cap for remainder
```

**Validity (skip with reason):** entry ≥ TP1 → `NO_ROOM` · net RR to TP1 < `min_rr` → `LOW_RR` · entry ≤ SL → `INVALID`.
Note: the 0.5 ATR trigger uses part of the distance to TP1; `LOW_RR` will filter small σ days.

| Phase | Rule |
|---|---|
| Before TP1 | Fixed SL. No trail |
| TP1 hit | Close 50 %; SL → entry ± (round-trip fees + 1 tick) |
| After TP1 | Each closed 5m bar: `SL = max(SL, highest_high_since_TP1 − 1.0 × ATR14)` |
| TP2 hit | Close remainder |
| Stop moves | Toward profit only, never wider |
| SL + TP same bar | SL first |
| Session reset while open | Keep frozen TP prices; ATR keeps updating for the trail |

### Position sizing
```
risk_usd = start_of_day_equity × risk_pct × oi_factor   # $300 → $3.00 (STRONG) / $1.50 (WEAK)
qty      = risk_usd / (|entry − SL| + round-trip fee per unit price)
lev_req  = qty × entry / equity
skip if lev_req > max_leverage or qty < MEXC min contract size
```
Backtest (`oi_gate = off`): `oi_factor = 1.0`.

---

## 6. Account rules (UTC day, own account)

| Rule | Behaviour |
|---|---|
| Daily loss cap | Realized ≤ −3 % ($9.00 at $300) → no new entries until 00:00 UTC |
| Open positions at halt | Run to normal exit |
| Concurrency | Max `max_concurrent` |

Risk note: top-50 movers trend hard; band-walking days produce repeated failed fades. ATR-level confluence, `max_attempts_side`, the OI gate and `trend_guard` limit this.

---

## 7. Events emitted

| Event | Payload |
|---|---|
| `ATR_LEVELS` | symbol, pdc, atr_d, levels[] (at 00:00 UTC / pool entry) |
| `BAND_TOUCH` | symbol, side, ext, band_value, σ |
| `LEVEL_CONFLUENCE` | symbol, side, ext, level_m, level_price, dist_atr |
| `ATR_TRIGGER` | symbol, side, close, ext, rev_atr_actual |
| `VP_EVAL` | symbol, buy_ratio, sell_ratio, hvn, result (`VP_PASS`/`VP_FAIL`) |
| `OI_EVAL` | symbol, d_oi_pct, z, tier, oi_factor, extreme_tag |
| `ENTRY_LONG` / `ENTRY_SHORT` | symbol, entry, sl, tp1, tp2, qty, notional, lev_req, risk_usd, oi_tier |
| `TP1_HIT` / `TP2_HIT` | symbol, price, pnl, fees, r_multiple |
| `SL_TO_BE` | symbol, new_sl |
| `TRAIL_UPDATED` | symbol, new_sl, highest_high, atr |
| `SL_HIT` / `TRAIL_HIT` | symbol, price, pnl, fees, r_multiple |
| `SETUP_RESET` | symbol, reason (`WINDOW`, `BACK_INSIDE`, `POOL_EXIT`, `SESSION_RESET`) |
| `ENTRY_SKIPPED` | symbol, reason (`NO_ROOM`, `LOW_RR`, `VP_FAIL`, `OI_FAIL`, `OI_NA`, `WARMUP`, `MAX_ATTEMPTS`, `TREND_GUARD`, leverage, min size, concurrency) |
| `DAILY_HALT` | reason `LOSS_CAP`, day_pnl |
| `DAY_RESET` | start_of_day_equity |

All events carry `module = VWAP_SD_VP` and `account_id`.

---

## 8. Backtest harness

- Replay MEXC `Day1` (levels) + `Min1` (profile) + `Min5` (signals) + `Min15` (trend guard). `vp_split = clv`, `oi_gate = off`.
- Universe replay: rebuild top-50 pool per 15m step (OI floor not reconstructable → document); apply §1.1 exclusions.
- Fees: per-symbol; slippage default 1 tick.
- **Break down by:** level multiple hit (0.236 … 1.618) · `rev_atr` 0.3 / 0.5 / 0.75 · `trail_atr` 0.75 / 1.0 / 1.5 · `side_mult` 1.0 / 1.25 / 1.5 · `trend_guard` on/off · UTC hour · VP_PASS vs VP_FAIL (shadow-log failed setups).
- Compare: with vs without ATR-level confluence (measures A's value).
- Forward paper: OI gate on, `trades` split recorded alongside `clv`. After ≥ 100 triggers: expectancy by OI tier (FAIL shadow-logged vs WEAK vs STRONG), `clv` vs `trades` agreement.

---

## 9. Acceptance tests

1. VWAP and σ reset at 00:00 UTC; match TradingView (±0.1 %).
2. ATR levels = PDC ± m × ATR14(Day1) of previous day; fixed through the UTC day.
3. No setup inside the first 12 bars after reset.
4. Band touch without ATR-level confluence never arms.
5. New extreme updates `ext` and re-checks confluence.
6. Trigger only on close ≥ ext + 0.5 × ATR14 within 6 bars; window expiry → IDLE.
7. Profile uses only bars closed ≤ trigger bar; bar volume spread across bins sums exactly.
8. CLV split matches a hand-computed fixture; `H = L` → 50/50.
9. Long requires `BUY_HEAVY`; short requires `SELL_HEAVY`.
10. OI tiers: ΔOI ≤ 0 → FAIL; z 0.5–1.5 → WEAK at 0.5 % risk; z ≥ 1.5 → STRONG at 1.0 %; < 6h history → NA blocked.
11. No trailing before TP1; after TP1 SL only rises (long) by the chandelier rule.
12. TP prices frozen at trigger bar; unchanged after session reset.
13. Third trigger on the same side in one session → `MAX_ATTEMPTS`.
14. BTC/ETH/BNB and stock/ETF contracts never enter.
15. After −3 % realized: zero new entries; open position managed.
16. Same-bar SL + TP resolves to SL.

---

## 10. Deviations / additions

| Method | TSS version | Why |
|---|---|---|
| "Pivot highs and lows" | Replaced by daily ATR levels (PDC anchor) | User decision v1.2 |
| — | ATR reversal trigger (0.5 × ATR) | User decision v1.2; replaces pivot confirmation |
| — | ATR chandelier trail after TP1 | User decision v1.2 |
| "Volume profile buy/sell volume" | CLV approximation in backtest, trade stream forward | MEXC klines have no taker split |
| "Open interest should match" | Tiered z-score gate; also scales risk | Adapts per symbol |
| — | ±1σ / VWAP targets, warm-up, attempt cap, optional trend guard | Not specified in method |
