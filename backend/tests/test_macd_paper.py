"""MACD paper test plumbing: 1m archive clamp, rolling bars, trading window, state restore."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tss.agents.macd_paper import KEEP, MacdPaperAgent
from tss.archive import store
from tss.archive import sync as archive_sync
from tss.clients.models import Kline
from tss.domain import macd_engine as eng
from tss.domain import macd_triple_div as m

NOW = datetime(2026, 11, 23, 12, 10, 30, tzinfo=UTC)


class FakeFutures:
    def __init__(self) -> None:
        self.calls: list[tuple[str, datetime, datetime]] = []

    async def klines(self, symbol: str, code: str, start: datetime, end: datetime) -> list[Kline]:
        self.calls.append((code, start, end))
        step = {"Min1": timedelta(minutes=1), "Min15": timedelta(minutes=15)}[code]
        out, t = [], start
        while t <= end + step:  # the forming bar is included, as MEXC does
            out.append(Kline(open_time=t, open=1, high=2, low=0.5, close=1.5, volume=10, amount=15))
            t += step
        return out


def agent_with(fake: FakeFutures) -> MacdPaperAgent:
    a = MacdPaperAgent.__new__(MacdPaperAgent)
    a.deps = type("D", (), {"futures": fake})()  # type: ignore[assignment]
    a.rows = {}
    return a


def test_window_blackouts_cover_asia_to_us_close() -> None:
    bo = m.window_blackouts(0, 21)

    def blocked(h: int, mi: int) -> bool:
        tod = h * 60 + mi
        return any(a <= tod < b for a, b in bo)

    assert blocked(0, 10) and blocked(14, 45)  # spec blackouts
    assert blocked(21, 0) and blocked(23, 59)  # after the US close
    assert not blocked(10, 0) and not blocked(20, 59) and not blocked(0, 30)
    assert m.window_blackouts(2, 24) == ((0, 30), (870, 900), (0, 120))


def test_extend_loads_then_appends_closed_bars_only() -> None:
    fake = FakeFutures()
    a = agent_with(fake)
    sem, failed = asyncio.Semaphore(2), {}
    asyncio.run(a._extend("X_USDT", "1m", NOW, sem, failed))
    rows = a.rows["X_USDT"]["1m"]
    assert len(rows) == KEEP["1m"] and not failed
    assert rows[-1][0] == datetime(2026, 11, 23, 12, 9, tzinfo=UTC)  # 12:10 is still forming
    later = NOW + timedelta(minutes=2)
    asyncio.run(a._extend("X_USDT", "1m", later, sem, failed))
    assert rows[-1][0] == datetime(2026, 11, 23, 12, 11, tzinfo=UTC)
    assert len(rows) == KEEP["1m"]  # trimmed, no duplicates
    assert [r[0] for r in rows] == sorted({r[0] for r in rows})


def test_extend_reloads_after_long_idle() -> None:
    fake = FakeFutures()
    a = agent_with(fake)
    sem, failed = asyncio.Semaphore(2), {}
    asyncio.run(a._extend("X_USDT", "15m", NOW, sem, failed))
    old_last = a.rows["X_USDT"]["15m"][-1][0]
    asyncio.run(a._extend("X_USDT", "15m", NOW + timedelta(days=30), sem, failed))
    rows = a.rows["X_USDT"]["15m"]
    assert rows[0][0] > old_last and len(rows) == KEEP["15m"]  # reloaded, no 30-day catch-up


class _Session:
    async def commit(self) -> None:
        return None


class _Factory:
    def __call__(self) -> _Factory:
        return self

    async def __aenter__(self) -> _Session:
        return _Session()

    async def __aexit__(self, *a: Any) -> None:
        return None


def test_1m_first_backfill_is_clamped_to_29_days(monkeypatch: pytest.MonkeyPatch) -> None:
    async def none_stored(*a: Any, **k: Any) -> None:
        return None

    async def sink(*a: Any, **k: Any) -> int:
        return 0

    monkeypatch.setattr(store, "last_open_time", none_stored)
    monkeypatch.setattr(store, "insert_bars", sink)
    fake = FakeFutures()
    asyncio.run(archive_sync.sync_symbol(fake, _Factory(), "X_USDT", "1m", NOW, 90))  # type: ignore[arg-type]
    first_start = fake.calls[0][1]
    assert timedelta(days=28, hours=23) < NOW - first_start <= timedelta(days=29, minutes=1)
    fake.calls.clear()
    asyncio.run(archive_sync.sync_symbol(fake, _Factory(), "X_USDT", "15m", NOW, 90))  # type: ignore[arg-type]
    assert NOW - fake.calls[0][1] >= timedelta(days=89)  # other intervals keep backfill_days


def test_state_roundtrip_survives_a_shift_of_the_bar_arrays() -> None:
    base = 24 * 60 * 100 + 12 * 60

    def sym(offset: int) -> eng.Sym:
        n = 40
        mins = list(range(base - offset, base - offset + n))
        s = m.Series1m([2.0] * n, [1.0] * n, [1.5] * n, [1.0] * n, [0.0] * n, [0.0] * n, [50.0] * n)
        ct = eng.Contract(0.01, 1.0, 1.0, 1.0, m.Fees(0.0, 0.0001))
        return eng.Sym(
            name="X_USDT",
            ct=ct,
            mins=mins,
            idx={mm: i for i, mm in enumerate(mins)},
            s=s,
            o=[1.5] * n,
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

    a = sym(0)
    e1 = eng.Engine([a], m.Params(), use_pool=False)
    e1.equity, e1.sod, e1.day, e1.day_pnl, e1.halted = 287.5, 290.0, 100, -2.5, None
    setup = m.Setup(m.REG_BEAR, -1, 10, 90.0, 20, 100.0, 2, True, False, 15)
    plan = m.Plan(97.6, 100.01, 88.5, 80.0, 3.0)
    sizing = m.Sizing(10.0, 1.0, 3.0, 97.6, 2.0)
    a.arm = eng.Arm(setup, plan, sizing, 21)
    a.entries = {base + 10: 1}
    a.last_exit = {base + 10: "SL"}
    state = e1.dump_state()

    b = sym(10)  # the same minutes now sit 10 positions later in the arrays
    e2 = eng.Engine([b], m.Params(), use_pool=False)
    notes = e2.restore_state(state)
    assert not notes
    assert (e2.equity, e2.sod, e2.day_pnl) == (287.5, 290.0, -2.5)
    assert b.arm is not None and (b.arm.setup.p1, b.arm.setup.xi, b.arm.setup.a_idx) == (20, 30, 25)
    assert b.arm.placed == 31 and b.entries == {base + 10: 1} and b.last_exit == {base + 10: "SL"}

    # bars that scrolled out of the buffer: the pending order is dropped, never mis-attached
    c = sym(-30)
    e3 = eng.Engine([c], m.Params(), use_pool=False)
    assert e3.restore_state(state) and c.arm is None


def test_ist_window_wraps_utc_midnight() -> None:
    from tss.core.settings import MacdPaperCfg

    c = MacdPaperCfg(window_start_ist="05:00", window_end_ist="00:00")
    assert c.window_utc_minutes() == (1410, 1110)  # 23:30 UTC -> 18:30 UTC
    assert c.in_window(1410) and c.in_window(0) and c.in_window(1109)
    assert not c.in_window(1110) and not c.in_window(1409)
    bo = m.window_blackouts_min(*c.window_utc_minutes())

    def blocked(tod: int) -> bool:
        return any(a <= tod < b for a, b in bo)

    assert blocked(15) and blocked(880) and blocked(1110) and blocked(1409)  # spec + outside
    assert not blocked(60) and not blocked(1000) and not blocked(1410)


def test_loss_cap_can_be_switched_off() -> None:
    from dataclasses import replace

    from tss.domain.macd_engine import Engine

    on = Engine([], m.Params(), use_pool=False)
    off = Engine([], replace(m.Params(), daily_loss_pct=0.0), use_pool=False)
    off.halted = "LOSS_CAP"
    off.step(1_000_000, detect=False)  # restored LOSS_CAP halt is cleared when the cap is off
    assert off.halted is None
    assert on.prm.daily_loss_pct == 0.03
