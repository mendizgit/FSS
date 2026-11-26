"""The trade plan saved with each closed paper trade (analysis only; nothing reads it back)."""

from __future__ import annotations

from typing import Any

import pytest

from test_macd_backtest_engine import BASE, engine, mk_sym
from tss.db.repositories.macd_paper import trade_row
from tss.domain import macd_engine as bt
from tss.domain import macd_triple_div as m


def sym() -> Any:
    return mk_sym([97.0] * 6, [100.5] * 6, [96.5] * 6, taker=0.001)


def filled() -> tuple[Any, Any]:
    """A short sell-stop armed on bar 2 (X on bar 1, A on bar 0) that fills on bar 3."""
    sy = sym()
    eng: Any = engine(sy)
    plan = m.Plan(98.0, 101.0, 90.0, 85.0, 2.0)
    st = m.Setup(m.REG_BEAR, -1, 1, 95.0, 1, 100.0, 1, False, False, 0)
    sy.arm = bt.Arm(st, plan, m.Sizing(7.0, 7.0, 1.5, 686.0, 2.3), 2)
    eng.process_arm(sy, sy.arm, 3, BASE + 3)
    assert sy.pos is not None
    return eng, sy


def iso(mm: int) -> str | None:
    return bt._iso(mm)


def test_closed_trade_keeps_its_plan() -> None:
    eng, sy = filled()
    eng.close_all(sy, sy.pos, 101.01, False, "SL", BASE + 4)
    d = trade_row(eng.trades[0])["details"]
    assert (d["plan_entry"], d["plan_sl"], d["tp1"], d["tp2"]) == (98.0, 101.0, 90.0, 85.0)
    assert (d["final_sl"], d["sl_moved"]) == (101.0, False)
    assert (d["contracts"], d["qty"], d["notional_usdt"]) == (7.0, 7.0, 686.0)
    assert (d["fee_taker"], d["tick"], d["be_trigger_r"]) == (0.001, 0.01, 1.0)
    assert (d["x_price"], d["a_price"]) == (100.0, 95.0)
    assert (d["armed_bar_at"], d["p1_bar_at"]) == (iso(BASE + 2), iso(BASE + 1))
    assert (d["x_bar_at"], d["a_bar_at"]) == (iso(BASE + 1), iso(BASE))


def test_moved_stop_is_recorded_and_planned_stop_kept() -> None:
    eng, sy = filled()
    eng._to_be(sy, sy.pos)
    eng.close_all(sy, sy.pos, 97.0, False, "BE", BASE + 4)
    d = eng.trades[0]["details"]
    assert d["sl_moved"] and d["final_sl"] < d["plan_sl"] == 101.0


def test_open_position_keeps_bar_times_through_state_restore() -> None:
    eng, _ = filled()
    state = eng.dump_state()
    state["syms"]["X_USDT"]["pos"]["setup"]["xi"] = None  # bar scrolled out of the buffer
    sy2 = sym()
    eng2: Any = engine(sy2)
    eng2.restore_state(state)
    eng2.close_all(sy2, sy2.pos, 101.01, False, "SL", BASE + 4)
    d = eng2.trades[0]["details"]
    assert (d["armed_bar_at"], d["x_bar_at"], d["a_bar_at"]) == (
        iso(BASE + 2),
        iso(BASE + 1),
        iso(BASE),
    )


def test_position_saved_before_this_change_still_loads() -> None:
    eng, _ = filled()
    state = eng.dump_state()
    for key in ("armed_m", "x_m", "a_m"):
        del state["syms"]["X_USDT"]["pos"][key]
    sy2 = sym()
    eng2: Any = engine(sy2)
    eng2.restore_state(state)
    eng2.close_all(sy2, sy2.pos, 101.01, False, "SL", BASE + 4)
    d = eng2.trades[0]["details"]
    assert (d["armed_bar_at"], d["x_bar_at"], d["a_bar_at"]) == (None, None, None)
    assert d["plan_sl"] == pytest.approx(101.0)
