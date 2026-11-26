"""Shadow copy: session-open window, filter option, seeding and the comparison figures."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from test_macd_backtest_engine import mk_sym
from tss.agents.macd_books import fresh_copy, held_names
from tss.domain import macd_engine as bt
from tss.domain import macd_triple_div as m
from tss.domain.paper_compare import copy_stats
from tss.domain.session_open import in_session_open_window


def _minute(month: int, day: int, hour: int, minute: int) -> int:
    return int(datetime(2026, month, day, hour, minute, tzinfo=UTC).timestamp()) // 60


def test_filter_is_off_by_default() -> None:
    assert m.Params().session_block_min == 0
    assert not in_session_open_window(_minute(11, 26, 1, 10), 0)


def test_window_boundaries_use_closed_5m_bars() -> None:
    # the 00:00 and 01:00 UTC windows join: first bar closes 00:05, last 02:00 (valid to 02:04)
    assert not in_session_open_window(_minute(11, 26, 0, 4), 60)
    assert in_session_open_window(_minute(11, 26, 0, 5), 60)
    assert in_session_open_window(_minute(11, 26, 1, 30), 60)
    assert in_session_open_window(_minute(11, 26, 2, 4), 60)
    assert not in_session_open_window(_minute(11, 26, 2, 5), 60)


def test_new_york_open_follows_daylight_saving() -> None:
    # winter: 09:30 New York = 14:30 UTC; summer: 13:30 UTC
    assert in_session_open_window(_minute(11, 26, 15, 15), 60)
    assert not in_session_open_window(_minute(11, 26, 14, 0), 60)
    assert in_session_open_window(_minute(7, 15, 14, 0), 60)
    assert not in_session_open_window(_minute(7, 15, 15, 15), 60)


def test_held_names_and_fresh_copy_drop_orders() -> None:
    mem = {"A": {"arm": {"x": 1}}, "B": {"pos": None, "arm": None}, "C": {"pos": {"x": 1}}}
    assert held_names(mem) == {"A", "C"}


def test_fresh_copy_shares_prices_but_not_history() -> None:
    sy = mk_sym([1.0], [1.0], [1.0])
    sy.entries[1], sy.stop_n = 2, 3  # type: ignore[attr-defined]
    twin = fresh_copy(sy)  # type: ignore[arg-type]
    assert twin.s is sy.s and twin.entries == {} and twin.stop_n == 0  # type: ignore[attr-defined]
    twin.entries[5] = 1
    assert 5 not in sy.entries  # type: ignore[attr-defined]
    assert replace(m.Params(), session_block_min=60).session_block_min == 60


def test_copy_stats() -> None:
    s = copy_stats([(10.0, 1.0), (-4.0, 1.0), (-4.0, 1.0), (2.0, 1.0)])
    assert (s.trades, s.wins, s.net_usdt, s.fees_usdt) == (4, 2, 4.0, 4.0)
    assert s.profit_factor == 1.5
    assert s.net_without_best_usdt == -6.0
    assert s.max_drawdown_usdt == 8.0
    empty = copy_stats([])
    assert empty.profit_factor is None and empty.net_without_best_usdt == 0.0


def test_engine_blocks_arming_only_inside_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = m.Plan(100.0, 99.0, 102.0, 105.0, 2.0)
    sizing = m.Sizing(10.0, 10.0, 1.5, 1000.0, 3.0)
    monkeypatch.setattr(m, "make_plan", lambda *a, **k: plan)
    monkeypatch.setattr(m, "size_position", lambda *a, **k: sizing)
    sy = mk_sym([99.8] * 3, [99.9] * 3, [99.6] * 3)
    st = m.Setup(m.REG_BULL, 1, 0, 105.0, 1, 99.5, 1, False, False)
    prm = replace(m.Params(), require_level=False)
    inside, outside = _minute(11, 26, 1, 10), _minute(11, 26, 12, 0)
    live = bt.Engine([sy], prm, False)
    shadow = bt.Engine([sy], replace(prm, session_block_min=60), False)
    assert isinstance(live.try_arm(sy, st, 1, inside, None), bt.Arm)
    assert shadow.try_arm(sy, st, 1, inside, None) == bt.SESSION_OPEN
    assert isinstance(shadow.try_arm(sy, st, 1, outside, None), bt.Arm)
