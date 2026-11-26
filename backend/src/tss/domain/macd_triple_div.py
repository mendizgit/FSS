"""MACD triple-divergence setup detection, Fibonacci trade plan and sizing.

Spec: agent-kit/reference/STRATEGY_MACD_TRIPLE_DIVERGENCE.md (§4 setups, §5 prices, §7 sizing).
Pure functions on closed 1m bars. Offline analysis only: nothing here talks to an exchange.

Assumptions beyond the spec text (documented in the backtest report):
- P1 candidates are scanned newest first; the first that passes all conditions is used.
- Hidden setups use the RSI/volume analogues of the regular ones for the extra units.
- MACD failure: X = lowest low since P1 (long only), hist > 0 on every bar from P1 to now.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from tss.indicators.macd_div import Pivot
from tss.indicators.primitives import isnan

REG_BEAR, REG_BULL = "REG_BEAR", "REG_BULL"
HID_BULL, HID_BEAR = "HID_BULL", "HID_BEAR"
MACD_FAIL = "MACD_FAIL"

NO_ROOM, LOW_RR, LATE = "NO_ROOM", "LOW_RR", "LATE"
LEVERAGE, MIN_SIZE = "LEVERAGE", "MIN_SIZE"
COOLDOWN, STOP_TIGHT = "COOLDOWN", "STOP_TIGHT"


@dataclass(frozen=True)
class Params:
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    rsi_len: int = 14
    atr_len: int = 14
    pivot_lr: int = 3
    div_min: int = 5
    div_max: int = 60
    ind_win: int = 3
    level_pivot_len: int = 5
    level_tol_atr: float = 0.25
    require_level: bool = True
    fib_entry: float = 0.236
    fib_tp1: float = 0.382
    fib_tp2: float = 0.667
    order_ttl: int = 20
    max_reentries: int = 2
    cooldown_stops: int = (
        0  # skip a symbol for the rest of the trading day after this many SL (0 = off)
    )
    min_stop_pct: float = 0.0  # skip setups whose entry-to-SL distance is below this share of entry
    unit_risk_pct: float = 0.005
    max_units: int = 3
    min_rr: float = 1.0
    be_trigger_r: float = 1.0
    runner_mode: bool = False
    daily_loss_pct: float = 0.03
    daily_profit_pct: float = 0.03
    daily_profit_usdt: float | None = None  # absolute target; overrides daily_profit_pct when set
    day_offset_min: int = 0  # trading day starts at this minute of the UTC day (0 = UTC midnight)
    start_capital: float = 300.0
    max_leverage: float = 10.0
    slippage_ticks: int = 1
    hidden_trend_filter: bool = True
    macd_fail_short: bool = False
    fail_window: int = 10
    fail_ratio: float = 0.25
    blackouts_utc: tuple[tuple[int, int], ...] = ((0, 30), (870, 900))  # minutes of UTC day
    session_block_min: int = 0  # shadow copy only: no arm this long after a session open (0 = off)


def window_blackouts(start_hour: int, end_hour: int) -> tuple[tuple[int, int], ...]:
    """Spec blackouts (00:00-00:30 and 14:30-15:00 UTC) plus everything outside the trading
    window [start_hour, end_hour) UTC: no new arms or entries there, positions still managed."""
    out = [(0, 30), (870, 900)]
    if start_hour > 0:
        out.append((0, start_hour * 60))
    if end_hour < 24:
        out.append((end_hour * 60, 1440))
    return tuple(out)


def window_blackouts_min(start_min: int, end_min: int) -> tuple[tuple[int, int], ...]:
    """Like window_blackouts but in minutes of the UTC day; end_min <= start_min wraps past
    midnight (window = [start, 1440) + [0, end))."""
    out = [(0, 30), (870, 900)]
    if start_min < end_min:
        if start_min > 0:
            out.append((0, start_min))
        if end_min < 1440:
            out.append((end_min, 1440))
    else:
        out.append((end_min, start_min))
    return tuple(out)


@dataclass(frozen=True)
class Series1m:
    """Closed 1m bars plus indicators, aligned by index."""

    high: Sequence[float]
    low: Sequence[float]
    close: Sequence[float]
    vol: Sequence[float]
    macd: Sequence[float]
    hist: Sequence[float]
    rsi: Sequence[float]


@dataclass(frozen=True)
class Setup:
    kind: str
    d: int  # +1 long, -1 short
    p1: int  # P1 centre index (identifies the setup for re-entries)
    a: float  # opposite extreme price
    xi: int  # bar index of X
    x: float  # extreme price
    units: int
    rsi_div: bool
    vol_div: bool
    a_idx: int = 0  # bar index of A


@dataclass(frozen=True)
class Plan:
    entry: float
    sl: float
    tp1: float
    tp2: float
    rr: float


@dataclass(frozen=True)
class Fees:
    maker: float
    taker: float


def _hi(xs: Sequence[float], a: int, b: int) -> float:
    """max over [a, b] inclusive (NaN-safe: NaN if any NaN)."""
    seg = xs[a : b + 1]
    return math.nan if any(isnan(v) for v in seg) else max(seg)


def _lo(xs: Sequence[float], a: int, b: int) -> float:
    seg = xs[a : b + 1]
    return math.nan if any(isnan(v) for v in seg) else min(seg)


def _argmin(xs: Sequence[float], a: int, b: int) -> int:
    return min(range(a, b + 1), key=lambda i: xs[i])


def _argmax(xs: Sequence[float], a: int, b: int) -> int:
    return max(range(a, b + 1), key=lambda i: xs[i])


def _units(rsi_div: bool, vol_div: bool, prm: Params) -> int:
    return min(1 + int(rsi_div) + int(vol_div), prm.max_units)


def _regular(s: Series1m, t: int, pv: Pivot, d: int, prm: Params) -> Setup | None:
    """Regular divergence. d=-1: new high above P1 (bearish); d=+1: new low below P1."""
    c1, w = pv.centre, prm.ind_win
    if d < 0:
        if not s.high[t] > pv.price:
            return None
        a = _argmin(s.low, c1 + 1, t)
        if a < t and s.high[t] < _hi(s.high, a, t - 1):
            return None
        ext, a_price = s.high[t], s.low[a]
        m_new, m_old = _hi(s.macd, a, t), _hi(s.macd, c1 - w, c1 + w)
        r_new, r_old = _hi(s.rsi, a, t), _hi(s.rsi, c1 - w, c1 + w)
        macd_ok, rsi_ok = m_new < m_old, r_new < r_old
        kind = REG_BEAR
    else:
        if not s.low[t] < pv.price:
            return None
        a = _argmax(s.high, c1 + 1, t)
        if a < t and s.low[t] > _lo(s.low, a, t - 1):
            return None
        ext, a_price = s.low[t], s.high[a]
        m_new, m_old = _lo(s.macd, a, t), _lo(s.macd, c1 - w, c1 + w)
        r_new, r_old = _lo(s.rsi, a, t), _lo(s.rsi, c1 - w, c1 + w)
        macd_ok, rsi_ok = m_new > m_old, r_new > r_old
        kind = REG_BULL
    if isnan(m_new) or isnan(m_old) or not macd_ok:
        return None
    rsi_div = not (isnan(r_new) or isnan(r_old)) and rsi_ok
    vol_div = s.vol[t] < s.vol[c1]
    return Setup(kind, d, c1, a_price, t, ext, _units(rsi_div, vol_div, prm), rsi_div, vol_div, a)


def _hidden(s: Series1m, t: int, pv: Pivot, d: int, macd15: float, prm: Params) -> Setup | None:
    """Hidden divergence. d=+1: higher low (bullish); d=-1: lower high (bearish)."""
    c1, w = pv.centre, prm.ind_win
    if d > 0:
        if not s.low[t] > pv.price or (prm.hidden_trend_filter and not macd15 > 0):
            return None
        a = _argmax(s.high, c1 + 1, t)
        if a < t and s.low[t] > _lo(s.low, a, t - 1):
            return None
        a_price, ext = s.high[a], s.low[t]
        m_new, m_old = _lo(s.macd, a, t), _lo(s.macd, c1 - w, c1 + w)
        r_new, r_old = _lo(s.rsi, a, t), _lo(s.rsi, c1 - w, c1 + w)
        macd_ok, rsi_ok = m_new < m_old, r_new < r_old
        kind = HID_BULL
    else:
        if not s.high[t] < pv.price or (prm.hidden_trend_filter and not macd15 < 0):
            return None
        a = _argmin(s.low, c1 + 1, t)
        if a < t and s.high[t] < _hi(s.high, a, t - 1):
            return None
        a_price, ext = s.low[a], s.high[t]
        m_new, m_old = _hi(s.macd, a, t), _hi(s.macd, c1 - w, c1 + w)
        r_new, r_old = _hi(s.rsi, a, t), _hi(s.rsi, c1 - w, c1 + w)
        macd_ok, rsi_ok = m_new > m_old, r_new > r_old
        kind = HID_BEAR
    if isnan(m_new) or isnan(m_old) or not macd_ok:
        return None
    rsi_div = not (isnan(r_new) or isnan(r_old)) and rsi_ok
    vol_div = s.vol[t] < s.vol[c1]
    return Setup(kind, d, c1, a_price, t, ext, _units(rsi_div, vol_div, prm), rsi_div, vol_div, a)


def _macd_fail_long(s: Series1m, t: int, pv: Pivot, prm: Params) -> Setup | None:
    c1 = pv.centre
    if not (s.hist[t] > 0 and s.hist[t] > s.hist[t - 1]):  # cheap pre-checks: hist hooks up
        return None
    if _lo(s.low, t - prm.fail_window, t) >= pv.price:
        return None
    xi = _argmin(s.low, c1 + 1, t)
    if not s.low[xi] < pv.price or t - xi > prm.fail_window or xi <= c1:
        return None
    hist = s.hist[c1 : t + 1]
    if any(isnan(h) or h <= 0 for h in hist):
        return None
    recent = s.hist[t - prm.fail_window + 1 : t + 1]
    if not min(recent) <= prm.fail_ratio * max(hist):
        return None
    a = _argmax(s.high, c1, xi)
    return Setup(MACD_FAIL, 1, c1, s.high[a], xi, s.low[xi], prm.max_units, False, False, a)


def still_valid(s: Series1m, t: int, st: Setup, prm: Params) -> bool:
    """Does an armed setup's divergence still hold on closed bar `t`? (§6 ARMED -> CANCELLED)"""
    c1, w = st.p1, prm.ind_win
    if st.kind == MACD_FAIL:
        return all(not isnan(h) and h > 0 for h in s.hist[c1 : t + 1])
    if st.kind in (REG_BEAR, HID_BEAR):
        new, old = _hi(s.macd, st.a_idx, t), _hi(s.macd, c1 - w, c1 + w)
    else:
        new, old = _lo(s.macd, st.a_idx, t), _lo(s.macd, c1 - w, c1 + w)
    if isnan(new) or isnan(old):
        return False
    if st.kind == REG_BEAR:
        return new < old
    if st.kind == REG_BULL:
        return new > old
    return new > old if st.kind == HID_BEAR else new < old


def find_setups(
    s: Series1m,
    t: int,
    pivot_highs: Sequence[Pivot],
    pivot_lows: Sequence[Pivot],
    macd15: float,
    prm: Params,
) -> list[Setup]:
    """All valid setups on closed bar `t`. pivot_* hold only pivots already confirmed at t,
    oldest first. MACD divergence is mandatory for every type (spec §4)."""
    out: list[Setup] = []
    lo_t = t - prm.div_max

    def scan(pivs: Sequence[Pivot]) -> list[Pivot]:
        found = []
        for pv in reversed(pivs):
            if pv.centre < lo_t:
                break
            if t - pv.centre >= prm.div_min:
                found.append(pv)
        return found

    highs, lows = scan(pivot_highs), scan(pivot_lows)
    for pv in highs:
        st = _regular(s, t, pv, -1, prm)
        if st:
            out.append(st)
            break
    for pv in lows:
        st = _regular(s, t, pv, +1, prm)
        if st:
            out.append(st)
            break
    for pv in lows:
        st = _hidden(s, t, pv, +1, macd15, prm)
        if st:
            out.append(st)
            break
    for pv in highs:
        st = _hidden(s, t, pv, -1, macd15, prm)
        if st:
            out.append(st)
            break
    for pv in lows:
        st = _macd_fail_long(s, t, pv, prm)
        if st:
            out.append(st)
            break
    return out


def round_tick(price: float, tick: float) -> float:
    return round(round(price / tick) * tick, 12)


def make_plan(st: Setup, origin: float | None, tick: float, fees: Fees, prm: Params) -> Plan | str:
    """Fibonacci entry/SL/targets (§5) or a skip reason (NO_ROOM / LOW_RR)."""
    d, x = st.d, st.x
    leg_small = abs(st.a - x)
    if origin is None or leg_small <= 0:
        return NO_ROOM
    leg_big = abs(origin - x)
    entry = round_tick(x + d * prm.fib_entry * leg_small + d * tick, tick)
    sl = round_tick(x - d * tick, tick)
    tp1 = round_tick(x + d * prm.fib_tp1 * leg_big - d * tick, tick)
    tp2 = round_tick(x + d * prm.fib_tp2 * leg_big - d * tick, tick)
    if d * (tp1 - entry) <= 0:
        return NO_ROOM
    reward = d * (tp1 - entry) - entry * fees.taker - tp1 * fees.maker
    risk = d * (entry - sl) + entry * fees.taker + sl * fees.taker
    if risk <= 0 or reward / risk < prm.min_rr:
        return LOW_RR
    return Plan(entry, sl, tp1, tp2, reward / risk)


@dataclass(frozen=True)
class Sizing:
    contracts: float
    qty: float  # base-coin quantity
    risk_usd: float
    notional: float
    lev_req: float


def size_position(
    plan: Plan,
    units: int,
    sod_equity: float,
    equity: float,
    contract_size: float,
    vol_unit: float,
    min_vol: float,
    fees: Fees,
    prm: Params,
) -> Sizing | str:
    """qty = risk_usd / (|entry - SL| + round-trip fee per unit price) (§7)."""
    risk_usd = units * sod_equity * prm.unit_risk_pct
    per_unit = abs(plan.entry - plan.sl) + plan.entry * fees.taker + plan.sl * fees.taker
    qty = risk_usd / per_unit
    contracts = math.floor(qty / contract_size / vol_unit) * vol_unit
    if contracts < min_vol:
        return MIN_SIZE
    qty = contracts * contract_size
    notional = qty * plan.entry
    lev = notional / equity if equity > 0 else math.inf
    if lev > prm.max_leverage:
        return LEVERAGE
    return Sizing(contracts, qty, risk_usd, notional, lev)
