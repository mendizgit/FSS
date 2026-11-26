"""A pending order or open position must not lose 1m bars (failed fetch, late bar, long gap)."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from test_macd_backtest_engine import BASE, mk_sym
from test_macd_paper_restart import LATEST, NOW, Futures, Session, saved_state
from tss.agents import macd_books as books
from tss.agents import macd_paper as agent_mod
from tss.agents.base import PARTIAL, SUCCESS, AgentResult, Deps
from tss.clients.models import Kline
from tss.core.errors import DataSourceError
from tss.core.settings import MacdPaperCfg
from tss.domain import macd_engine as bt
from tss.domain import macd_triple_div as m

SPIKE = NOW.replace(second=0)  # the only bar that touches the stop (99.0)
SPIKE_MINUTE = LATEST + 1


class Faulty(Futures):
    """HELD_USDT 1m bars can fail, arrive late, or arrive with the older part missing."""

    fault: str | None = None

    async def klines(self, symbol: str, code: str, start: datetime, end: datetime) -> list[Kline]:
        hit = symbol == "HELD_USDT" and code == "Min1"
        if hit and self.fault == "error":
            raise DataSourceError("test", "P7", "klines", "simulated timeout")
        if hit and self.fault == "late":
            return []
        out = await super().klines(symbol, code, start, end)
        if hit and self.fault == "truncated":
            return out[-450:]
        if hit:
            return [k.model_copy(update={"low": 98.5}) if k.open_time == SPIKE else k for k in out]
        return out


class Harness:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, last_minute: int = LATEST - 1) -> None:
        self.trades: list[dict[str, Any]] = []
        self.saved_minute = last_minute
        state = saved_state()
        state["syms"]["HELD_USDT"]["pos"] |= {"entry": 100.0, "sl": 99.0}

        async def load_state(session: object, state_id: int = 1) -> tuple[dict[str, Any], int]:
            return state, last_minute

        async def insert_trades(session: object, rows: list[dict[str, Any]]) -> None:
            self.trades.extend(rows)

        async def save_state(session: object, st: object, minute: int, *a: object) -> None:
            self.saved_minute = minute

        monkeypatch.setattr(agent_mod.repo, "load_state", load_state)
        monkeypatch.setattr(agent_mod.repo, "insert_trades", insert_trades)
        monkeypatch.setattr(agent_mod.repo, "save_state", save_state)
        cfg = MacdPaperCfg(enabled=True)
        cfg = cfg.model_copy(update={"shadow": cfg.shadow.model_copy(update={"enabled": False})})
        config = SimpleNamespace(
            thresholds=SimpleNamespace(
                macd_paper=cfg, universe=SimpleNamespace(quote_asset="USDT")
            ),
            denylist=SimpleNamespace(is_denied=lambda *a: False),
        )
        self.futures = Faulty()
        deps = Deps(cast(Any, config), cast(Any, Session), cast(Any, self.futures), cast(Any, None))
        self.agent = agent_mod.MacdPaperAgent(deps)

    def run(self, minutes_later: int, fault: str | None = None) -> AgentResult:
        self.futures.fault = fault
        return asyncio.run(self.agent.run(uuid.uuid4(), NOW + timedelta(minutes=minutes_later)))

    def exits(self) -> list[tuple[str, int]]:
        return [(t["exit_reason"], int(t["exit_at"].timestamp()) // 60) for t in self.trades]


@pytest.mark.parametrize("fault", ["error", "late"])
def test_one_bad_fetch_does_not_lose_the_bar(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    h = Harness(monkeypatch)
    assert h.run(0).status == SUCCESS
    bad = h.run(1, fault)
    assert (bad.status, bad.meta["behind"], h.saved_minute) == (PARTIAL, 1, LATEST)
    assert h.trades == []
    assert h.run(2).status == SUCCESS
    assert h.exits() == [("SL", SPIKE_MINUTE)]


def test_gap_longer_than_catchup_limit_is_replayed(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness(monkeypatch)
    h.run(0)
    res = h.run(180)
    assert (res.meta["behind"], res.meta["data_gap"]) == (0, [])
    assert h.exits() == [("SL", SPIKE_MINUTE)]


def test_incomplete_load_waits_and_refetches(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness(monkeypatch, last_minute=LATEST - 600)  # restart after 10 h
    bad = h.run(0, "truncated")
    assert (bad.status, h.saved_minute, h.trades) == (PARTIAL, LATEST - 600, [])
    good = h.run(1)
    assert (good.meta["behind"], good.meta["data_gap"]) == (0, [])
    assert h.exits() == [("SL", SPIKE_MINUTE)]


def test_unrecoverable_bars_close_the_position_as_data_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    h = Harness(monkeypatch, last_minute=LATEST - 3000)  # older than the 1500 loaded bars
    res = h.run(0)
    assert (res.status, res.meta["data_gap"]) == (PARTIAL, ["HELD_USDT"])
    assert h.exits() == [("DATA_GAP", LATEST - agent_mod.KEEP["1m"] + 1)]
    assert h.trades[0]["exit_price"] == pytest.approx(99.99)  # first open minus one tick
    assert h.saved_minute == LATEST


def test_resolve_gap_cancels_a_pending_order() -> None:
    sy = mk_sym([100.0], [100.0], [100.0])
    setup = m.Setup(m.REG_BULL, 1, 0, 99.0, 0, 100.0, 0, False, False)
    sy.arm = bt.Arm(  # type: ignore[attr-defined]
        setup,
        m.Plan(101.0, 100.0, 103.0, 105.0, 2.0),
        m.Sizing(**asdict(m.Sizing(10.0, 10.0, 1.5, 1010.0, 3.4))),
        0,
    )
    eng = bt.Engine([cast(Any, sy)], m.Params(), False)
    eng.resolve_gap(cast(Any, sy), BASE)
    assert sy.arm is None and eng.cancels[bt.DATA_GAP] == 1 and eng.trades == []  # type: ignore[attr-defined]


def test_replay_plan_limits() -> None:
    sy = cast(Any, mk_sym([1.0] * 5, [1.0] * 5, [1.0] * 5))  # bars BASE .. BASE+4
    # flat copy: the catch-up limit still applies
    assert books.plan_replay([sy], set(), BASE - 500, BASE, 120).first == BASE - 119
    held = {sy.name}
    # never past the newest held bar, never moving while the held symbol is not built
    assert books.plan_replay([sy], held, BASE, BASE + 9, 120).target == BASE + 4
    assert books.plan_replay([], held, BASE, BASE + 9, 120).target == BASE
