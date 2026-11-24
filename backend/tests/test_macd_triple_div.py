"""MACD triple-divergence: setup detection, Fibonacci plan, sizing (spec §4, §5, §7, §12)."""

from __future__ import annotations

import pytest

from tss.domain import macd_triple_div as m
from tss.indicators.macd_div import Pivot, merge_levels
from tss.indicators.macd_div import macd as macd_fn

PRM = m.Params()
NOFEE = m.Fees(maker=0.0, taker=0.0)
N, P1, A_IDX, T = 30, 10, 15, 20


def bearish_series(
    macd_new: float = 1.0, rsi_new: float = 60.0, vol_new: float = 5.0
) -> m.Series1m:
    """P1 high 105 at bar 10, A low 95 at bar 15, new high 106 at bar 20."""
    high, low = [100.0] * N, [99.0] * N
    high[P1], high[T] = 105.0, 106.0
    low[A_IDX] = 95.0
    macd = [0.0] * N
    rsi = [50.0] * N
    vol = [10.0] * N
    macd[P1] = 2.0
    rsi[P1] = 70.0
    for i in range(A_IDX, T + 1):
        macd[i] = macd_new
        rsi[i] = rsi_new
    vol[T] = vol_new
    close = [(h + lo) / 2 for h, lo in zip(high, low, strict=True)]
    return m.Series1m(high, low, close, vol, macd, [0.0] * N, rsi)


def pv_high() -> list[Pivot]:
    return [Pivot(P1, P1 + 3, 105.0)]


def test_regular_bearish_three_units() -> None:
    out = m.find_setups(bearish_series(), T, pv_high(), [], 0.0, PRM)
    st = next(s for s in out if s.kind == m.REG_BEAR)
    assert (st.d, st.units, st.rsi_div, st.vol_div) == (-1, 3, True, True)
    assert st.x == 106.0 and st.a == 95.0


def test_units_follow_flags() -> None:
    only_macd = bearish_series(rsi_new=80.0, vol_new=20.0)
    st = next(s for s in m.find_setups(only_macd, T, pv_high(), [], 0.0, PRM) if s.d < 0)
    assert st.units == 1
    macd_rsi = bearish_series(vol_new=20.0)
    st = next(s for s in m.find_setups(macd_rsi, T, pv_high(), [], 0.0, PRM) if s.d < 0)
    assert st.units == 2


def test_no_setup_without_macd_divergence() -> None:
    # RSI and volume both diverge but MACD makes a higher peak -> nothing (acceptance 1)
    s = bearish_series(macd_new=3.0)
    assert m.find_setups(s, T, pv_high(), [], 0.0, PRM) == []


def test_pivot_too_recent_is_ignored() -> None:
    recent = [Pivot(T - 2, T + 1, 105.0)]
    assert m.find_setups(bearish_series(), T, recent, [], 0.0, PRM) == []


def test_fib_prices_match_spec_example() -> None:
    st = m.Setup(m.REG_BEAR, -1, P1, 90.0, T, 100.0, 1, False, False)
    plan = m.make_plan(st, 70.0, 0.01, NOFEE, PRM)
    assert isinstance(plan, m.Plan)
    assert plan.entry == pytest.approx(97.63)  # 97.64 - tick
    assert plan.sl == pytest.approx(100.01)
    assert plan.tp1 == pytest.approx(88.55)  # 88.54 + tick
    assert plan.tp2 == pytest.approx(80.00)  # 79.99 + tick


def test_long_plan_mirrors() -> None:
    st = m.Setup(m.REG_BULL, 1, P1, 110.0, T, 100.0, 1, False, False)
    plan = m.make_plan(st, 130.0, 0.01, NOFEE, PRM)
    assert isinstance(plan, m.Plan)
    assert plan.entry == pytest.approx(102.37)
    assert plan.sl == pytest.approx(99.99)
    assert plan.tp1 == pytest.approx(111.45)


def test_no_room_and_low_rr() -> None:
    st = m.Setup(m.REG_BEAR, -1, P1, 90.0, T, 100.0, 1, False, False)
    assert m.make_plan(st, 99.0, 0.01, NOFEE, PRM) == m.NO_ROOM  # TP1 not beyond entry
    assert m.make_plan(st, None, 0.01, NOFEE, PRM) == m.NO_ROOM
    # small big leg: reward < risk
    assert m.make_plan(st, 88.0, 0.01, NOFEE, PRM) == m.LOW_RR
    # fees can push a marginal setup under min_rr
    assert isinstance(m.make_plan(st, 70.0, 0.01, NOFEE, PRM), m.Plan)
    assert m.make_plan(st, 70.0, 0.01, m.Fees(maker=0.0, taker=0.05), PRM) == m.LOW_RR


def test_sizing_units_and_leverage() -> None:
    plan = m.Plan(entry=97.63, sl=100.01, tp1=88.55, tp2=80.0, rr=3.8)
    one = m.size_position(plan, 1, 300.0, 300.0, 0.01, 1.0, 1.0, NOFEE, PRM)
    three = m.size_position(plan, 3, 300.0, 300.0, 0.01, 1.0, 1.0, NOFEE, PRM)
    assert isinstance(one, m.Sizing) and isinstance(three, m.Sizing)
    assert one.risk_usd == pytest.approx(1.5) and three.risk_usd == pytest.approx(4.5)
    assert one.qty == pytest.approx(0.63) and three.qty == pytest.approx(1.89)  # floor to 0.01
    # tiny stop distance -> leverage gate
    tight = m.Plan(entry=100.0, sl=100.001, tp1=90.0, tp2=80.0, rr=9.0)
    assert m.size_position(tight, 1, 300.0, 300.0, 0.001, 0.001, 0.001, NOFEE, PRM) == m.LEVERAGE


def test_min_size_skip() -> None:
    plan = m.Plan(entry=100.0, sl=110.0, tp1=80.0, tp2=70.0, rr=2.0)
    # risk 1.5 / 10 = 0.15 coin, contract 1 coin -> 0 contracts < minVol 1
    assert m.size_position(plan, 1, 300.0, 300.0, 1.0, 1.0, 1.0, NOFEE, PRM) == m.MIN_SIZE


def test_macd_failure_long_gets_max_units() -> None:
    n = 40
    low = [100.0] * n
    high = [101.0] * n
    low[10] = 95.0  # P1 pivot low centre
    for i in range(20, 31):
        low[i] = 94.0 - 0.0 * i  # new lower low at/after 20
    low[26] = 93.0  # X, within 10 bars of t=30
    hist = [1.0] * n
    for i in range(27, 30):
        hist[i] = 0.1  # fades toward zero but stays > 0
    hist[29] = 0.1
    hist[30] = 0.2  # hooks up
    s = m.Series1m(high, low, [100.5] * n, [10.0] * n, [0.0] * n, hist, [50.0] * n)
    out = m.find_setups(s, 30, [], [Pivot(10, 13, 95.0)], 0.0, PRM)
    fail = [x for x in out if x.kind == m.MACD_FAIL]
    assert fail and fail[0].units == PRM.max_units and fail[0].x == 93.0


def test_macd_and_levels_helpers() -> None:
    close = [float(i % 7) for i in range(120)]
    line, sig, hist = macd_fn(close)
    assert len(line) == len(sig) == len(hist) == 120
    assert hist[-1] == pytest.approx(line[-1] - sig[-1])
    assert merge_levels([100.0, 100.1, 105.0], 0.5) == pytest.approx([100.05, 105.0])
