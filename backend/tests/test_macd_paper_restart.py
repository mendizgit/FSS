"""Restart with an open order/position in a symbol that has left the top-N pool."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tss.agents import macd_paper as agent_mod
from tss.agents.base import SUCCESS, Deps
from tss.clients.mexc_futures import ContractSpec
from tss.clients.models import FuturesTicker, Kline
from tss.core.settings import MacdPaperCfg
from tss.domain import macd_engine as bt
from tss.domain import macd_triple_div as m

NOW = datetime(2026, 11, 26, 12, 0, 5, tzinfo=UTC)
LATEST = int(NOW.timestamp()) // 60 - 1


class Futures:
    """HELD_USDT is not in the tickers, so it is outside the pool. All bars are flat at 100."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def contract_specs(self) -> dict[str, ContractSpec]:
        return {
            n: ContractSpec(
                symbol=n,
                tick=0.01,
                size=1.0,
                vol_unit=1.0,
                min_vol=1.0,
                maker=0.0,
                taker=0.0,
                zones=(),
            )
            for n in ("TOP_USDT", "HELD_USDT")
        }

    async def tickers(self) -> list[FuturesTicker]:
        return [FuturesTicker(symbol="TOP_USDT", amount24=1e9)]

    async def klines(self, symbol: str, code: str, start: datetime, end: datetime) -> list[Kline]:
        self.calls.append((symbol, code))
        step = timedelta(minutes={"Min1": 1, "Min15": 15, "Min60": 60}[code])
        out, t = [], start
        while t <= end:
            out.append(
                Kline(open_time=t, open=100, high=100.1, low=99.9, close=100, volume=1, amount=100)
            )
            t += step
        return out


class Session:
    async def __aenter__(self) -> Session:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def commit(self) -> None:
        return None


def saved_state() -> dict[str, Any]:
    """A LONG whose stop (100.0) is inside the next bar's range."""
    setup = m.Setup(m.REG_BULL, 1, 0, 99.0, 0, 100.0, 0, False, False)
    pos = {
        "setup": {**asdict(setup), "p1": LATEST - 10, "xi": LATEST - 5, "a_idx": LATEST - 8},
        "plan": asdict(m.Plan(101.0, 100.0, 103.0, 105.0, 2.0)),
        "sizing": asdict(m.Sizing(10.0, 10.0, 1.5, 1010.0, 3.4)),
        "entry": 101.0,
        "sl": 100.0,
        "qty_left": 10.0,
        "entry_m": LATEST - 3,
        "r_dist": 1.0,
        "p1_m": LATEST - 10,
    }
    state = bt.Engine([], m.Params(), True).dump_state()
    state["syms"] = {"HELD_USDT": {"arm": None, "pos": pos, "entries": {}, "last_exit": {}}}
    return state


def test_restart_manages_held_symbol_outside_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    trades: list[dict[str, Any]] = []
    state = saved_state()

    async def load_state(session: object, state_id: int = 1) -> tuple[dict[str, Any], int]:
        return state, LATEST - 1

    async def insert_trades(session: object, rows: list[dict[str, Any]]) -> None:
        trades.extend(rows)

    async def save_state(*args: object) -> None:
        return None

    monkeypatch.setattr(agent_mod.repo, "load_state", load_state)
    monkeypatch.setattr(agent_mod.repo, "insert_trades", insert_trades)
    monkeypatch.setattr(agent_mod.repo, "save_state", save_state)
    cfg = MacdPaperCfg(enabled=True)
    cfg = cfg.model_copy(update={"shadow": cfg.shadow.model_copy(update={"enabled": False})})
    config = SimpleNamespace(
        thresholds=SimpleNamespace(macd_paper=cfg, universe=SimpleNamespace(quote_asset="USDT")),
        denylist=SimpleNamespace(is_denied=lambda *a: False),
    )
    futures = Futures()
    deps = Deps(cast(Any, config), cast(Any, Session), cast(Any, futures), cast(Any, None))
    agent = agent_mod.MacdPaperAgent(deps)

    res = asyncio.run(agent.run(uuid.uuid4(), NOW))

    assert res.meta["missing_held"] == []
    assert res.status == SUCCESS
    assert [(t["symbol"], t["exit_reason"]) for t in trades] == [("HELD_USDT", "SL")]
    # warm-up only: once loaded, an outside-pool symbol's 15m bars are not refreshed again
    futures.calls.clear()
    asyncio.run(agent.run(uuid.uuid4(), NOW + timedelta(minutes=15)))
    assert ("HELD_USDT", "Min15") not in futures.calls
