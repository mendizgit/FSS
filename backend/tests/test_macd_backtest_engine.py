"""Backtest engine rules (spec §6-§8, acceptance 6, 8, 10, 11, 15) on hand-built bars."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tss.domain import macd_engine as bt
from tss.domain import macd_triple_div as m

BASE = 24 * 60 * 100 + 12 * 60  # a UTC noon minute (not in a blackout)
PRM = m.Params()


def mk_sym(opens: list[float], highs: list[float], lows: list[float], taker: float = 0.0) -> object:
    n = len(opens)
    s = m.Series1m(highs, lows, opens, [1.0] * n, [0.0] * n, [0.0] * n, [50.0] * n)
    ct = bt.Contract(0.01, 1.0, 1.0, 1.0, m.Fees(maker=0.0, taker=taker))
    return bt.Sym(
        name="X_USDT",
        ct=ct,
        mins=list(range(BASE, BASE + n)),
        idx={BASE + i: i for i in range(n)},
        s=s,
        o=opens,
        ph=[],
        pl=[],
        ph_conf=[],
        pl_conf=[],
        ph_cent=[],
        pl_cent=[],
        m15_idx={},
        macd15=[],
        p15h=[],
        p15l=[],
        pool_ok=[],
        h1_idx={},
        h1_atr=[],
        h1_pivh=[],
        h1_pivl=[],
        d_keys=[],
        d_high=[],
        d_low=[],
        d_pivh=[],
        d_pivl=[],
    )


def long_pos(sy: object, entry: float = 100.0, sl: float = 99.0, tp1: float = 102.0) -> object:
    st = m.Setup(m.REG_BULL, 1, 1, 105.0, 5, 99.5, 1, False, False)
    plan = m.Plan(entry, sl, tp1, 105.0, 2.0)
    sz = m.Sizing(10.0, 10.0, 1.5, 1000.0, 3.0)
    return bt.Pos(st, plan, sz, entry, sl, 10.0, BASE, abs(entry - sl))


def engine(sy: object, use_pool: bool = False) -> object:
    eng = bt.Engine([sy], PRM, use_pool)
    eng.day = BASE // 1440
    return eng


def test_same_bar_sl_and_tp_resolves_to_sl() -> None:
    sy = mk_sym([100.0, 100.0], [100.5, 103.0], [99.8, 98.5])
    eng = engine(sy)
    sy.pos = long_pos(sy)
    eng.pos_sym = sy
    eng.manage(sy, sy.pos, 1, BASE + 1, fill_bar=False)
    assert sy.pos is None and eng.trades[0]["reason"] == "SL"
    assert eng.trades[0]["net"] < 0


def test_tp1_closes_whole_position_in_beginner_mode() -> None:
    sy = mk_sym([100.0, 100.0], [100.5, 102.5], [99.8, 99.9])
    eng = engine(sy)
    sy.pos = long_pos(sy)
    eng.pos_sym = sy
    eng.manage(sy, sy.pos, 1, BASE + 1, fill_bar=False)
    assert eng.trades[0]["reason"] == "TP1"
    assert eng.trades[0]["net"] == pytest.approx(20.0)  # 10 qty x 2.0, no fees
    assert eng.equity == pytest.approx(320.0)


def test_breakeven_moves_once_at_one_r_and_never_widens() -> None:
    sy = mk_sym([100.0] * 4, [100.2, 101.2, 101.0, 100.9], [99.8, 99.6, 100.5, 100.4])
    eng = engine(sy)
    pos = long_pos(sy)
    sy.pos, eng.pos_sym = pos, sy
    eng.manage(sy, pos, 1, BASE + 1, fill_bar=False)  # touches +1R -> BE from next bar
    assert pos.be_done and pos.sl > pos.entry
    be_sl = pos.sl
    eng.manage(sy, pos, 2, BASE + 2, fill_bar=False)
    assert pos.sl == be_sl  # unchanged, never widened or re-moved
    assert sy.pos is pos


def test_fill_bar_checks_sl_but_not_tp() -> None:
    # reaches TP1 (103 >= 102) but not SL (99.5 > 99): the fill bar does not take profit
    sy = mk_sym([100.0], [103.0], [99.5])
    eng = engine(sy)
    pos = long_pos(sy)
    sy.pos, eng.pos_sym = pos, sy
    eng.manage(sy, pos, 0, BASE, fill_bar=True)
    assert sy.pos is pos and not eng.trades
    # a bar that reaches both: SL wins on the fill bar
    sy2 = mk_sym([100.0], [103.0], [98.9])
    eng2 = engine(sy2)
    pos2 = long_pos(sy2)
    sy2.pos, eng2.pos_sym = pos2, sy2
    eng2.manage(sy2, pos2, 0, BASE, fill_bar=True)
    assert eng2.trades[0]["reason"] == "SL"


def test_daily_loss_cap_halts_new_entries() -> None:
    sy = mk_sym([100.0, 100.0], [100.5, 100.5], [99.0, 99.0])
    eng = engine(sy)
    pos = long_pos(sy)
    pos.qty_left = 10.0
    eng.sod = 300.0
    eng.realize(sy, pos, 90.0, 10.0, False)  # -100 USDT -> beyond the 3 % cap (9 USDT)
    assert eng.halted == "LOSS_CAP" and eng.halt_days["LOSS_CAP"] == 1
    eng.detect(sy, 1, BASE + 1)
    assert sy.arm is None


def test_profit_target_halts() -> None:
    sy = mk_sym([100.0], [100.5], [99.0])
    eng = engine(sy)
    pos = long_pos(sy)
    eng.sod = 300.0
    eng.realize(sy, pos, 110.0, 10.0, True)  # +100 USDT
    assert eng.halted == "PROFIT_TARGET"


def test_blackout_cancels_pending_arm() -> None:
    sy = mk_sym([100.0, 100.0], [100.5, 100.5], [99.9, 99.9])
    eng = engine(sy)
    plan = m.Plan(98.0, 101.0, 90.0, 85.0, 2.0)
    st = m.Setup(m.REG_BEAR, -1, 1, 95.0, 0, 100.0, 1, False, False)
    sy.arm = bt.Arm(st, plan, m.Sizing(1.0, 1.0, 1.5, 100.0, 1.0), 0)
    midnight = (BASE // 1440) * 1440 + 10  # 00:10 UTC is inside 00:00-00:30
    assert eng.blackout(midnight) and not eng.blackout(BASE)
    eng.process_arm(sy, sy.arm, 1, midnight)
    assert sy.arm is None and eng.cancels["BLACKOUT"] == 1


def test_pool_exit_cancels_arm_but_position_is_still_managed() -> None:
    sy = mk_sym([100.0, 100.0], [100.5, 102.5], [99.9, 99.9])
    eng = engine(sy, use_pool=True)  # pool_ok empty -> symbol is not in the pool
    plan = m.Plan(98.0, 101.0, 90.0, 85.0, 2.0)
    st = m.Setup(m.REG_BEAR, -1, 1, 95.0, 0, 100.0, 1, False, False)
    sy.arm = bt.Arm(st, plan, m.Sizing(1.0, 1.0, 1.5, 100.0, 1.0), 0)
    eng.process_arm(sy, sy.arm, 1, BASE + 1)
    assert sy.arm is None and eng.cancels["POOL_EXIT"] == 1
    pos = long_pos(sy)
    sy.pos, eng.pos_sym = pos, sy
    eng.manage(sy, pos, 1, BASE + 1, fill_bar=False)  # still managed -> TP1 at 102
    assert eng.trades[0]["reason"] == "TP1"


def test_stop_entry_gap_fills_at_open_with_slippage() -> None:
    sy = mk_sym([97.0, 97.0], [100.5, 100.5], [96.5, 96.5])
    eng = engine(sy)
    plan = m.Plan(98.0, 101.0, 90.0, 85.0, 2.0)  # short sell-stop at 98, bar opens at 97
    st = m.Setup(m.REG_BEAR, -1, 1, 95.0, 0, 100.0, 1, False, False)
    sy.arm = bt.Arm(st, plan, m.Sizing(1.0, 1.0, 1.5, 100.0, 1.0), 0)
    eng.process_arm(sy, sy.arm, 1, BASE + 1)
    assert sy.pos is not None
    assert sy.pos.entry == pytest.approx(97.0 - 0.01)  # open minus 1 tick slippage


def _setup() -> m.Setup:
    return m.Setup(m.REG_BULL, 1, 0, 105.0, 1, 99.5, 1, False, False)


def _stop_out(eng: object, sy: object, k: int) -> None:
    pos = long_pos(sy)
    sy.pos, eng.pos_sym = pos, sy
    eng.close_all(sy, pos, 99.0, False, "SL", BASE + k)


def test_cooldown_skips_symbol_after_n_stops_and_resets_next_day() -> None:
    sy = mk_sym([100.0] * 3, [100.5] * 3, [99.5] * 3)
    eng = bt.Engine([sy], replace(PRM, cooldown_stops=2, require_level=False), False)
    eng.day = BASE // 1440
    _stop_out(eng, sy, 0)
    assert eng.try_arm(sy, _setup(), 1, BASE + 1, None) != m.COOLDOWN  # 1 stop: still allowed
    _stop_out(eng, sy, 1)
    assert sy.stop_n == 2
    assert eng.try_arm(sy, _setup(), 2, BASE + 2, None) == m.COOLDOWN
    eng.day += 1  # next trading day: the count no longer applies
    assert eng.try_arm(sy, _setup(), 2, BASE + 2, None) != m.COOLDOWN


def test_cooldown_counts_only_sl_and_survives_state_restore() -> None:
    sy = mk_sym([100.0] * 3, [100.5] * 3, [99.5] * 3)
    eng = bt.Engine([sy], replace(PRM, cooldown_stops=2, require_level=False), False)
    eng.day = BASE // 1440
    pos = long_pos(sy)
    sy.pos, eng.pos_sym = pos, sy
    eng.close_all(sy, pos, 100.0, False, "BE", BASE)  # breakeven is not a stop
    assert sy.stop_n == 0
    _stop_out(eng, sy, 1)
    state = eng.dump_state()
    sy2 = mk_sym([100.0] * 3, [100.5] * 3, [99.5] * 3)
    eng2 = bt.Engine([sy2], replace(PRM, cooldown_stops=2, require_level=False), False)
    eng2.restore_state(state)
    assert (sy2.stop_day, sy2.stop_n) == (eng.day, 1)


def test_cooldown_off_by_default() -> None:
    sy = mk_sym([100.0] * 3, [100.5] * 3, [99.5] * 3)
    eng = bt.Engine([sy], replace(PRM, require_level=False), False)
    eng.day = BASE // 1440
    for k in range(3):
        _stop_out(eng, sy, k)
    assert eng.try_arm(sy, _setup(), 2, BASE + 2, None) != m.COOLDOWN


def test_min_stop_pct_skips_tight_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    sy = mk_sym([100.0] * 3, [100.5] * 3, [99.5] * 3)
    prm = replace(PRM, min_stop_pct=0.005, require_level=False)
    eng = bt.Engine([sy], prm, False)
    eng.day = BASE // 1440
    tight = m.Plan(100.0, 99.7, 102.0, 105.0, 2.0)  # 0.3 % stop
    wide = m.Plan(100.0, 99.0, 102.0, 105.0, 2.0)  # 1.0 % stop
    monkeypatch.setattr(m, "make_plan", lambda *a, **k: tight)
    assert eng.try_arm(sy, _setup(), 1, BASE + 1, None) == m.STOP_TIGHT
    monkeypatch.setattr(m, "make_plan", lambda *a, **k: wide)
    assert eng.try_arm(sy, _setup(), 1, BASE + 1, None) != m.STOP_TIGHT
