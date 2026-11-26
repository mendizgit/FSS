"""MACD triple-divergence replay engine, shared by the backtest and the live paper trader.

Spec: agent-kit/reference/STRATEGY_MACD_TRIPLE_DIVERGENCE.md. Simulation only: nothing here
talks to an exchange. Time is integer epoch minutes (open of the 1m bar); bar indices are
positions in the per-symbol arrays.

Replay rules: closed bars only; higher timeframes read only from bars closed before the 1m bar
closes; stop entry fills at the level (at the open when the bar gaps through it) plus slippage;
SL is checked before TP in the same bar (also on the fill bar); BE/stop moves apply from the next
bar; taker fee on entry and SL, maker fee on TP. Order flow (spec §9) is not evaluated.
"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from tss.domain import macd_triple_div as m
from tss.domain.session_open import in_session_open_window
from tss.indicators import primitives as pr
from tss.indicators.macd_div import Pivot, at_level, merge_levels, pivots
from tss.indicators.macd_div import macd as macd_fn

WARMUP_BARS = 1440  # backtest: first test bar = first 1m bar + 1 day (indicator warm-up)
SESSION_OPEN = "SESSION_OPEN"  # skip reason of the shadow session-open filter
DATA_GAP = "DATA_GAP"  # exit / cancel reason when missed 1m bars cannot be recovered


@dataclass(frozen=True)
class Contract:
    tick: float
    size: float
    vol_unit: float
    min_vol: float
    fees: m.Fees


@dataclass
class Arm:
    setup: m.Setup
    plan: m.Plan
    sizing: m.Sizing
    placed: int


@dataclass
class Pos:
    setup: m.Setup
    plan: m.Plan
    sizing: m.Sizing
    entry: float
    sl: float
    qty_left: float
    entry_m: int
    r_dist: float
    be_done: bool = False
    tp1_done: bool = False
    p1_m: int = 0  # P1 pivot as epoch-minute (stable key for re-entries)
    net: float = 0.0
    fees: float = 0.0
    reason: str = ""
    sl_moved: bool = False
    # taken at the fill, while the setup bar indices are valid (0 = unknown: older state)
    armed_m: int = 0  # bar whose close placed (or re-anchored) the order
    x_m: int = 0  # bar of the extreme price X
    a_m: int = 0  # bar of the opposite extreme A


def _iso(mm: int) -> str | None:
    return datetime.fromtimestamp(mm * 60, UTC).isoformat() if mm > 0 else None


@dataclass
class Sym:
    name: str
    ct: Contract
    mins: list[int]
    idx: dict[int, int]
    s: m.Series1m
    o: list[float]
    ph: list[Pivot]
    pl: list[Pivot]
    ph_conf: list[int]
    pl_conf: list[int]
    ph_cent: list[int]
    pl_cent: list[int]
    # 15m
    m15_idx: dict[int, int]
    macd15: list[float]
    p15h: list[Pivot]
    p15l: list[Pivot]
    pool_ok: list[bool]
    # 1h / 1d levels
    h1_idx: dict[int, int]
    h1_atr: list[float]
    h1_pivh: list[Pivot]
    h1_pivl: list[Pivot]
    d_keys: list[int]
    d_high: list[float]
    d_low: list[float]
    d_pivh: list[Pivot]
    d_pivl: list[Pivot]
    level_cache: dict[int, tuple[list[float], float]] = field(default_factory=dict)
    arm: Arm | None = None
    pos: Pos | None = None
    entries: dict[int, int] = field(default_factory=dict)
    last_exit: dict[int, str] = field(default_factory=dict)
    stop_day: int = -1  # trading day of the SL count below
    stop_n: int = 0  # SL exits on stop_day (cooldown rule)


def minute(dt: datetime) -> int:
    return int(dt.timestamp()) // 60


def pool_flags(r15: Sequence[tuple[Any, ...]], gates: bool) -> list[bool]:
    """Movers-pool gate per closed 15m bar (spec §1): |15m change| >= 1.5 %, RVOL >= 1.5 (bar
    turnover / median of the previous 96) and 24h turnover >= 1M USDT. The OI floor cannot be
    rebuilt from klines and is skipped. gates=False lets every bar through."""
    amt = [float(r[6] or 0.0) for r in r15]
    out: list[bool] = []
    for k, r in enumerate(r15):
        o_, c_ = float(r[1]), float(r[4])
        chg = abs(c_ - o_) / o_ * 100 if o_ else 0.0
        ok = False
        if k >= 96:
            med = statistics.median(amt[k - 96 : k])
            ok = (
                chg >= 1.5
                and med > 0
                and amt[k] / med >= 1.5
                and math.fsum(amt[k - 95 : k + 1]) >= 1_000_000
            )
        out.append(ok if gates else True)
    return out


def build_sym(
    name: str,
    ct: Contract,
    r1: Sequence[tuple[Any, ...]],
    r15: Sequence[tuple[Any, ...]],
    r60: Sequence[tuple[Any, ...]],
    prm: m.Params,
    gates: bool,
) -> Sym:
    mins = [minute(r[0]) for r in r1]
    o, h, lo, c = ([float(r[j]) for r in r1] for j in (1, 2, 3, 4))
    v = [float(r[5] or 0.0) for r in r1]
    line, _sig, hist = macd_fn(c, prm.macd_fast, prm.macd_slow, prm.macd_signal)
    s = m.Series1m(h, lo, c, v, line, hist, pr.rsi(c, prm.rsi_len))
    ph, pl = (
        pivots(h, prm.pivot_lr, prm.pivot_lr, True),
        pivots(lo, prm.pivot_lr, prm.pivot_lr, False),
    )
    # 15m
    m15 = [minute(r[0]) for r in r15]
    c15 = [float(r[4]) for r in r15]
    line15, _, _ = macd_fn(c15, prm.macd_fast, prm.macd_slow, prm.macd_signal)
    pool_ok = pool_flags(r15, gates)
    # 1h and 1d
    m60 = [minute(r[0]) for r in r60]
    h60, l60, c60 = ([float(r[j]) for r in r60] for j in (2, 3, 4))
    days: dict[int, list[float]] = {}
    for mm, hh, ll in zip(m60, h60, l60, strict=True):
        d = days.setdefault(mm // 1440, [-math.inf, math.inf])
        d[0], d[1] = max(d[0], hh), min(d[1], ll)
    keys = sorted(days)
    d_high, d_low = [days[k][0] for k in keys], [days[k][1] for k in keys]
    n = prm.level_pivot_len
    return Sym(
        name=name,
        ct=ct,
        mins=mins,
        idx={mm: i for i, mm in enumerate(mins)},
        s=s,
        o=o,
        ph=ph,
        pl=pl,
        ph_conf=[p.confirm for p in ph],
        pl_conf=[p.confirm for p in pl],
        ph_cent=[p.centre for p in ph],
        pl_cent=[p.centre for p in pl],
        m15_idx={mm: i for i, mm in enumerate(m15)},
        macd15=line15,
        p15h=pivots([float(r[2]) for r in r15], prm.pivot_lr, prm.pivot_lr, True),
        p15l=pivots([float(r[3]) for r in r15], prm.pivot_lr, prm.pivot_lr, False),
        pool_ok=pool_ok,
        h1_idx={mm: i for i, mm in enumerate(m60)},
        h1_atr=pr.atr(h60, l60, c60, prm.atr_len),
        h1_pivh=pivots(h60, n, n, True),
        h1_pivl=pivots(l60, n, n, False),
        d_keys=keys,
        d_high=d_high,
        d_low=d_low,
        d_pivh=pivots(d_high, n, n, True),
        d_pivl=pivots(d_low, n, n, False),
    )


def levels_at(sy: Sym, j: int, T: int, prm: m.Params) -> tuple[list[float], float]:
    """S/R levels known when 1h bar j has just closed (§3): 1h pivots (200 bars), 1d pivots
    (60 days) and the previous UTC day high/low, merged within 0.25 x ATR14(1h)."""
    if j in sy.level_cache:
        return sy.level_cache[j]
    atr = sy.h1_atr[j] if 0 <= j < len(sy.h1_atr) else math.nan
    if pr.isnan(atr):
        sy.level_cache[j] = ([], 0.0)
        return sy.level_cache[j]
    tol = prm.level_tol_atr * atr
    lv: list[float] = [
        p.price for p in sy.h1_pivh + sy.h1_pivl if p.confirm <= j and p.centre >= j - 200
    ]
    ncl = bisect_left(sy.d_keys, T // 1440)  # days fully closed at time T
    lv += [p.price for p in sy.d_pivh + sy.d_pivl if p.confirm <= ncl - 1 and p.centre >= ncl - 60]
    if ncl >= 1 and sy.d_keys[ncl - 1] == T // 1440 - 1:
        lv += [sy.d_high[ncl - 1], sy.d_low[ncl - 1]]
    sy.level_cache[j] = (merge_levels(lv, tol), tol)
    return sy.level_cache[j]


def _setup_dump(sy: Sym, st: m.Setup) -> dict[str, Any]:
    d = asdict(st)
    for k in ("p1", "xi", "a_idx"):
        d[k] = sy.mins[d[k]] if 0 <= d[k] < len(sy.mins) else None
    return d


def _setup_load(sy: Sym, d: dict[str, Any]) -> m.Setup | None:
    idx = {k: sy.idx.get(d[k]) if d[k] is not None else None for k in ("p1", "xi", "a_idx")}
    if any(v is None for v in idx.values()):
        return None
    return m.Setup(**{**d, **idx})


def _pos_dump(sy: Sym, p: Pos) -> dict[str, Any]:
    d = asdict(p)
    d["setup"] = _setup_dump(sy, p.setup)
    return d


def _pos_load(sy: Sym, d: dict[str, Any]) -> Pos:
    setup = _setup_load(sy, d["setup"])
    if setup is None:  # a position never reads the setup indices again; keep its facts
        raw = d["setup"]
        setup = m.Setup(**{**raw, "p1": 0, "xi": 0, "a_idx": 0})
    rest = {k: v for k, v in d.items() if k not in ("setup", "plan", "sizing")}
    return Pos(setup=setup, plan=m.Plan(**d["plan"]), sizing=m.Sizing(**d["sizing"]), **rest)


# ---------------------------------------------------------------- engine


class Engine:
    def __init__(self, syms: list[Sym], prm: m.Params, use_pool: bool) -> None:
        self.syms, self.prm, self.use_pool = syms, prm, use_pool
        self.equity = prm.start_capital
        self.sod = prm.start_capital
        self.day = -1
        self.day_pnl = 0.0
        self.halted: str | None = None
        self.halt_days: Counter[str] = Counter()
        self.pos_sym: Sym | None = None
        self.trades: list[dict[str, Any]] = []
        self.skips: Counter[str] = Counter()
        self.cancels: Counter[str] = Counter()
        self._seen: set[tuple[str, int, str, str]] = set()
        self.setups_seen = 0
        self.arms = 0

    # -- helpers
    def blackout(self, minute_of_time: int) -> bool:
        tod = minute_of_time % 1440
        return any(a <= tod < b for a, b in self.prm.blackouts_utc)

    def pool_at(self, sy: Sym, T: int) -> bool:
        if not self.use_pool:
            return True
        k = sy.m15_idx.get((T // 15) * 15 - 15)
        return bool(k is not None and sy.pool_ok[k])

    def skip(self, sy: Sym, st: m.Setup, reason: str) -> None:
        key = (sy.name, st.p1, st.kind, reason)
        if key not in self._seen:
            self._seen.add(key)
            self.skips[reason] += 1

    def cancel(self, sy: Sym, reason: str) -> None:
        sy.arm = None
        self.cancels[reason] += 1

    def trade_details(self, sy: Sym, pos: Pos) -> dict[str, Any]:
        """The plan behind a closed trade, for later analysis; nothing reads it back. Times are
        1m bar opens in UTC. Fee rates are the ones used at the close (as for fees and P&L)."""
        plan, sz, ct = pos.plan, pos.sizing, sy.ct
        return {
            "plan_entry": plan.entry,
            "plan_sl": plan.sl,
            "tp1": plan.tp1,
            "tp2": plan.tp2,
            "final_sl": pos.sl,
            "sl_moved": pos.sl_moved,
            "be_trigger_r": self.prm.be_trigger_r,
            "runner_mode": self.prm.runner_mode,
            "slippage_ticks": self.prm.slippage_ticks,
            "contracts": sz.contracts,
            "qty": sz.qty,
            "notional_usdt": sz.notional,
            "contract_size": ct.size,
            "tick": ct.tick,
            "fee_maker": ct.fees.maker,
            "fee_taker": ct.fees.taker,
            "armed_bar_at": _iso(pos.armed_m),
            "p1_bar_at": _iso(pos.p1_m),
            "x_price": pos.setup.x,
            "x_bar_at": _iso(pos.x_m),
            "a_price": pos.setup.a,
            "a_bar_at": _iso(pos.a_m),
        }

    # -- accounting
    def realize(self, sy: Sym, pos: Pos, price: float, qty: float, limit: bool) -> None:
        d, fees = pos.setup.d, sy.ct.fees
        gross = d * (price - pos.entry) * qty
        fee = qty * pos.entry * fees.taker + qty * price * (fees.maker if limit else fees.taker)
        net = gross - fee
        pos.net += net
        pos.fees += fee
        pos.qty_left -= qty
        self.equity += net
        self.day_pnl += net
        if self.halted is None:
            if self.prm.daily_loss_pct > 0 and self.day_pnl <= -self.prm.daily_loss_pct * self.sod:
                self.halted = "LOSS_CAP"
            elif self.day_pnl >= (
                self.prm.daily_profit_usdt
                if self.prm.daily_profit_usdt is not None
                else self.prm.daily_profit_pct * self.sod
            ):
                self.halted = "PROFIT_TARGET"
            if self.halted:
                self.halt_days[self.halted] += 1

    def close_all(
        self, sy: Sym, pos: Pos, price: float, limit: bool, reason: str, t_m: int
    ) -> None:
        self.realize(sy, pos, price, pos.qty_left, limit)
        pos.reason = reason
        st = pos.setup
        self.trades.append(
            {
                "symbol": sy.name,
                "kind": st.kind,
                "side": "LONG" if st.d > 0 else "SHORT",
                "units": st.units,
                "rsi_div": st.rsi_div,
                "vol_div": st.vol_div,
                "entry_t": datetime.fromtimestamp(pos.entry_m * 60, UTC).isoformat(),
                "exit_t": datetime.fromtimestamp(t_m * 60, UTC).isoformat(),
                "entry": pos.entry,
                "exit": price,
                "reason": reason,
                "net": pos.net,
                "fees": pos.fees,
                "r": pos.net / pos.sizing.risk_usd,
                "fee_free": sy.ct.fees.taker == 0 and sy.ct.fees.maker == 0,
                "rr_plan": pos.plan.rr,
                "risk_usd": pos.sizing.risk_usd,
                "lev": pos.sizing.lev_req,
                "details": self.trade_details(sy, pos),
            }
        )
        sy.last_exit[pos.p1_m] = reason
        if reason == "SL":
            if sy.stop_day != self.day:
                sy.stop_day, sy.stop_n = self.day, 0
            sy.stop_n += 1
        sy.pos = None
        self.pos_sym = None

    # -- bar handlers
    def manage(self, sy: Sym, pos: Pos, i: int, m_: int, fill_bar: bool) -> None:
        s, d, prm = sy.s, pos.setup.d, self.prm
        o, hi, lo = sy.o[i], s.high[i], s.low[i]
        tick = sy.ct.tick
        sl_hit = lo <= pos.sl if d > 0 else hi >= pos.sl
        if sl_hit:
            gap = o <= pos.sl if d > 0 else o >= pos.sl
            px = (o if gap and not fill_bar else pos.sl) - d * prm.slippage_ticks * tick
            reason = "BE" if pos.sl_moved else "SL"
            self.close_all(sy, pos, px, False, reason, m_)
            return
        if fill_bar:
            return
        tp = pos.plan.tp2 if pos.tp1_done else pos.plan.tp1
        if (hi >= tp) if d > 0 else (lo <= tp):
            if prm.runner_mode and not pos.tp1_done and pos.setup.units >= 2:
                units = pos.setup.units
                part = math.floor(pos.sizing.contracts * (units - 1) / units / sy.ct.vol_unit)
                part_qty = part * sy.ct.vol_unit * sy.ct.size
                if 0 < part_qty < pos.qty_left:
                    self.realize(sy, pos, tp, part_qty, True)
                    pos.tp1_done = True
                    self._to_be(sy, pos)
                    return
            self.close_all(sy, pos, tp, True, "TP2" if pos.tp1_done else "TP1", m_)
            return
        if not pos.be_done and (
            (hi >= pos.entry + prm.be_trigger_r * pos.r_dist)
            if d > 0
            else (lo <= pos.entry - prm.be_trigger_r * pos.r_dist)
        ):
            self._to_be(sy, pos)

    def _to_be(self, sy: Sym, pos: Pos) -> None:
        d, fees = pos.setup.d, sy.ct.fees
        buf = pos.entry * (fees.taker + fees.taker) + sy.ct.tick
        new_sl = pos.entry + d * buf
        if d * (new_sl - pos.sl) > 0:  # stops only move toward profit
            pos.sl, pos.sl_moved = new_sl, True
        pos.be_done = True

    def process_arm(self, sy: Sym, arm: Arm, i: int, m_: int) -> None:
        prm, d = self.prm, arm.setup.d
        if self.blackout(m_):
            return self.cancel(sy, "BLACKOUT")
        if self.halted:
            return self.cancel(sy, "HALT")
        if not self.pool_at(sy, m_):
            return self.cancel(sy, "POOL_EXIT")
        if i - arm.placed > prm.order_ttl:
            return self.cancel(sy, "TTL")
        o, hi, lo, entry = sy.o[i], sy.s.high[i], sy.s.low[i], arm.plan.entry
        beyond_tp1 = (o >= arm.plan.tp1) if d > 0 else (o <= arm.plan.tp1)
        if beyond_tp1:
            return self.cancel(sy, "TP1_UNFILLED")
        touched = (hi >= entry) if d > 0 else (lo <= entry)
        if not touched:
            return
        if self.pos_sym is not None:
            self.skips["CONCURRENCY"] += 1
            return self.cancel(sy, "CONCURRENCY")
        gap = (o >= entry) if d > 0 else (o <= entry)
        fill = (o if gap else entry) + d * prm.slippage_ticks * sy.ct.tick
        pkey = sy.mins[arm.setup.p1]
        sy.entries[pkey] = sy.entries.get(pkey, 0) + 1
        pos = Pos(
            setup=arm.setup,
            plan=arm.plan,
            sizing=arm.sizing,
            entry=fill,
            sl=arm.plan.sl,
            qty_left=arm.sizing.qty,
            entry_m=m_,
            p1_m=pkey,
            armed_m=sy.mins[arm.placed],
            x_m=sy.mins[arm.setup.xi],
            a_m=sy.mins[arm.setup.a_idx],
            r_dist=abs(fill - arm.plan.sl),
        )
        sy.arm, sy.pos, self.pos_sym = None, pos, sy
        self.manage(sy, pos, i, m_, fill_bar=True)

    def detect(self, sy: Sym, i: int, m_: int) -> None:
        prm, T, s = self.prm, m_ + 1, sy.s
        arm = sy.arm
        if arm is None and self.pos_sym is not None:
            return
        if self.blackout(T) or self.halted or not self.pool_at(sy, T):
            if arm is not None:
                self.cancel(
                    sy, "BLACKOUT" if self.blackout(T) else "HALT" if self.halted else "POOL_EXIT"
                )
            return
        if arm is not None and not m.still_valid(s, i, arm.setup, prm):
            return self.cancel(sy, "DIV_LOST")
        if arm is not None:
            st = arm.setup
            new_ext = (s.high[i] > st.x) if st.d < 0 else (s.low[i] < st.x)
            if not new_ext:
                return
        lo = bisect_left(sy.ph_cent, i - prm.div_max)
        hi_ = bisect_right(sy.ph_conf, i)
        lo2 = bisect_left(sy.pl_cent, i - prm.div_max)
        hi2 = bisect_right(sy.pl_conf, i)
        k15 = sy.m15_idx.get((T // 15) * 15 - 15)
        macd15 = sy.macd15[k15] if k15 is not None else math.nan
        setups = m.find_setups(s, i, sy.ph[lo:hi_], sy.pl[lo2:hi2], macd15, prm)
        if arm is not None:
            same = [x for x in setups if x.kind == arm.setup.kind]
            if not same:
                return self.cancel(sy, "DIV_LOST")
            setups = same
        for st in setups:
            self.setups_seen += 1
            res = self.try_arm(sy, st, i, T, k15)
            if isinstance(res, Arm):
                sy.arm = res
                self.arms += 1
                if arm is not None:
                    self.cancels["REANCHORED"] += 1
                return
            self.skip(sy, st, res)
        if arm is not None:
            self.cancel(sy, "REANCHOR_FAILED")

    def try_arm(self, sy: Sym, st: m.Setup, i: int, T: int, k15: int | None) -> Arm | str:
        prm = self.prm
        key = sy.mins[st.p1]
        n = sy.entries.get(key, 0)
        if n >= 1 + prm.max_reentries:
            return "MAX_REENTRY"
        if n >= 1 and sy.last_exit.get(key) != "SL":
            return "NOT_AFTER_SL"
        if prm.cooldown_stops > 0 and sy.stop_day == self.day and sy.stop_n >= prm.cooldown_stops:
            return m.COOLDOWN
        s = sy.s
        if prm.require_level:
            j = sy.h1_idx.get((T // 60) * 60 - 60)
            if j is None:
                return "NO_LEVELS"
            lv, tol = levels_at(sy, j, T, prm)
            if not at_level(lv, st.x, s.low[st.xi], s.high[st.xi], tol):
                return "NO_LEVEL"
        origin: float | None = None
        if k15 is not None:
            src, want_low = (sy.p15l, True) if st.d < 0 else (sy.p15h, False)
            hi_ = bisect_right([p.confirm for p in src], k15)
            for p in reversed(src[max(0, hi_ - 60) : hi_]):
                if (p.price < st.a) if want_low else (p.price > st.a):
                    origin = p.price
                    break
        plan = m.make_plan(st, origin, sy.ct.tick, sy.ct.fees, prm)
        if isinstance(plan, str):
            return plan
        if prm.min_stop_pct > 0 and abs(plan.entry - plan.sl) < prm.min_stop_pct * plan.entry:
            return m.STOP_TIGHT
        if (s.close[i] <= plan.entry) if st.d < 0 else (s.close[i] >= plan.entry):
            return m.LATE
        sz = m.size_position(
            plan,
            st.units,
            self.sod,
            self.equity,
            sy.ct.size,
            sy.ct.vol_unit,
            sy.ct.min_vol,
            sy.ct.fees,
            prm,
        )
        if isinstance(sz, str):
            return sz
        # checked last: it only blocks setups that would otherwise be armed
        if in_session_open_window(T, prm.session_block_min):
            return SESSION_OPEN
        return Arm(st, plan, sz, i)

    # -- persistence (live paper trader): indices are stored as epoch-minutes
    def dump_state(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for sy in self.syms:
            if sy.arm is None and sy.pos is None and not sy.entries and not sy.stop_n:
                continue
            out[sy.name] = {
                "arm": None
                if sy.arm is None
                else {
                    "setup": _setup_dump(sy, sy.arm.setup),
                    "plan": asdict(sy.arm.plan),
                    "sizing": asdict(sy.arm.sizing),
                    "placed_m": sy.mins[sy.arm.placed],
                },
                "pos": None if sy.pos is None else _pos_dump(sy, sy.pos),
                "entries": {str(k): v for k, v in sy.entries.items()},
                "last_exit": {str(k): v for k, v in sy.last_exit.items()},
                "stop_day": sy.stop_day,
                "stop_n": sy.stop_n,
            }
        return {
            "equity": self.equity,
            "sod": self.sod,
            "day": self.day,
            "day_pnl": self.day_pnl,
            "halted": self.halted,
            "halt_days": dict(self.halt_days),
            "skips": dict(self.skips),
            "cancels": dict(self.cancels),
            "setups_seen": self.setups_seen,
            "arms": self.arms,
            "syms": out,
        }

    def restore_state(self, state: dict[str, Any]) -> list[str]:
        """Reload account + per-symbol orders. Returns notes about anything that was dropped."""
        notes: list[str] = []
        self.equity, self.sod = state["equity"], state["sod"]
        self.day, self.day_pnl, self.halted = state["day"], state["day_pnl"], state["halted"]
        self.halt_days = Counter(state.get("halt_days", {}))
        self.skips = Counter(state.get("skips", {}))
        self.cancels = Counter(state.get("cancels", {}))
        self.setups_seen, self.arms = state.get("setups_seen", 0), state.get("arms", 0)
        by_name = {sy.name: sy for sy in self.syms}
        for name, d in state.get("syms", {}).items():
            sy = by_name.get(name)
            if sy is None:
                notes.append(f"{name}: no data loaded, orders dropped")
                continue
            sy.entries = {int(k): v for k, v in d.get("entries", {}).items()}
            sy.last_exit = {int(k): v for k, v in d.get("last_exit", {}).items()}
            sy.stop_day, sy.stop_n = d.get("stop_day", -1), d.get("stop_n", 0)
            if d.get("pos"):
                sy.pos = _pos_load(sy, d["pos"])
                self.pos_sym = sy
            if d.get("arm"):
                a = d["arm"]
                st = _setup_load(sy, a["setup"])
                placed = sy.idx.get(a["placed_m"])
                if st is None or placed is None:
                    notes.append(f"{name}: pending order dropped (bars no longer loaded)")
                else:
                    sy.arm = Arm(st, m.Plan(**a["plan"]), m.Sizing(**a["sizing"]), placed)
        return notes

    def _roll_day(self, mm: int) -> None:
        day = (mm - self.prm.day_offset_min) // 1440
        if day != self.day:
            self.day, self.sod, self.day_pnl, self.halted = day, self.equity, 0.0, None

    def resolve_gap(self, sy: Sym, mm: int) -> None:
        """Bars before `mm` are lost, so what happened to the order cannot be known: close the
        position at the open of `mm` (the first available price) or cancel the pending order."""
        self._roll_day(mm)
        if sy.pos is not None:
            pos = sy.pos
            px = sy.o[sy.idx[mm]] - pos.setup.d * self.prm.slippage_ticks * sy.ct.tick
            self.close_all(sy, pos, px, False, DATA_GAP, mm)
        elif sy.arm is not None:
            self.cancel(sy, DATA_GAP)

    def step(self, mm: int, detect: bool = True) -> None:
        """Process the closed 1m bar that opened at epoch-minute `mm` for every symbol.
        detect=False (catch-up after a gap) only manages existing orders and positions."""
        if self.halted == "LOSS_CAP" and self.prm.daily_loss_pct <= 0:
            self.halted = None  # cap switched off while a restored state was halted by it
        self._roll_day(mm)
        for sy in self.syms:
            i = sy.idx.get(mm)
            if i is None:
                continue
            if sy.pos is not None:
                self.manage(sy, sy.pos, i, mm, fill_bar=False)
            elif sy.arm is not None:
                self.process_arm(sy, sy.arm, i, mm)
            if sy.pos is None and detect:
                self.detect(sy, i, mm)

    def run(self, m_start: int, m_end: int) -> None:
        for mm in range(m_start, m_end):
            self.step(mm)
        for sy in self.syms:  # mark open positions to the last close (taker exit)
            if sy.pos is not None:
                self.close_all(sy, sy.pos, sy.s.close[-1], False, "EOD", m_end)
