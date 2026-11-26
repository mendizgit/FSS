"""Account bookkeeping shared by the live and shadow copies of the MACD paper trader, and the
shadow copy itself (same data and engine, plus the session-open filter; dummy money only).

The shadow starts as an exact copy of the live account at the first run where the live copy has
no pending order and no open position. After that the two never read each other's state.
"""

from __future__ import annotations

import copy
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tss.db.repositories import macd_paper as repo
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import Engine, Sym, minute

META = "shadow_meta"  # extra key of the shadow state row; the engine ignores it


def held_names(mem: dict[str, Any]) -> set[str]:
    """Symbols with a pending order or an open position."""
    return {n for n, d in mem.items() if d.get("arm") or d.get("pos")}


def rebind(
    eng: Engine, syms: list[Sym], saved: dict[str, Any] | None, mem: dict[str, Any]
) -> list[str]:
    """Swap in freshly built symbol arrays and re-attach orders/positions by epoch-minute.
    `saved` is the DB state on the first run after a restart, else None (the account is taken
    from the engine). `mem` remembers per-symbol orders while a symbol is idle."""
    if saved is not None:
        base = saved
    else:
        base = eng.dump_state()
        for sy in eng.syms:  # a symbol with nothing left to remember is forgotten
            if sy.name not in base["syms"]:
                mem.pop(sy.name, None)
        mem.update(base["syms"])
    eng.syms = syms
    eng.pos_sym = None
    loaded = {sy.name for sy in syms}
    return eng.restore_state({**base, "syms": {n: d for n, d in mem.items() if n in loaded}})


def merged_state(eng: Engine, syms: list[Sym], mem: dict[str, Any]) -> dict[str, Any]:
    """State to persist after stepping: the engine's account plus every remembered symbol."""
    base = eng.dump_state()
    for name in {sy.name for sy in syms} - set(base["syms"]):
        mem.pop(name, None)
    mem.update(base["syms"])
    return {**base, "syms": dict(mem)}


@dataclass(frozen=True)
class ReplayPlan:
    """Which closed 1m bars one copy processes in this run."""

    first: int
    target: int  # last bar to process; below `first` means wait
    gaps: dict[str, int]  # held symbol -> first available bar after unrecoverable ones


def plan_replay(
    syms: Sequence[Sym],
    held: set[str],
    last_minute: int | None,
    latest: int,
    max_catchup: int,
) -> ReplayPlan:
    """A flat copy replays at most `max_catchup` bars. A copy with a pending order or open
    position replays every missed bar and never moves past the newest bar of a held symbol."""
    if last_minute is None:
        return ReplayPlan(latest, latest, {})
    if not held:
        return ReplayPlan(max(last_minute + 1, latest - max_catchup + 1), latest, {})
    by_name = {sy.name: sy for sy in syms}
    first = last_minute + 1
    if not held <= set(by_name):
        return ReplayPlan(first, last_minute, {})
    target = min(latest, *(by_name[n].mins[-1] for n in held))
    gaps = {n: by_name[n].mins[0] for n in held if first < by_name[n].mins[0] <= target}
    return ReplayPlan(first, target, gaps)


def replay_bars(eng: Engine, plan: ReplayPlan, latest: int) -> None:
    by_name = {sy.name: sy for sy in eng.syms}
    for mm in range(plan.first, plan.target + 1):
        for name, resume in plan.gaps.items():
            if resume == mm:
                eng.resolve_gap(by_name[name], mm)
        eng.step(mm, detect=(mm == latest))  # no new setups while behind


def drop_truncated(
    rows: dict[str, dict[str, list[Any]]],
    held: set[str],
    last_minute: int | None,
    latest: int,
    keep: int,
) -> None:
    """A load that starts after a needed bar which is still inside the `keep` window is
    incomplete, not unrecoverable: forget the 1m rows so the next run fetches them again."""
    if last_minute is None or last_minute + 1 < latest - keep + 1:
        return
    for name in held:
        r1 = rows.get(name, {}).get("1m")
        if r1 and minute(r1[0][0]) > last_minute + 1:
            r1.clear()


def fresh_copy(sy: Sym) -> Sym:
    """Same price arrays (read-only), but no orders, position or entry history."""
    return replace(sy, arm=None, pos=None, entries={}, last_exit={}, stop_day=-1, stop_n=0)


class ShadowBook:
    def __init__(self, prm: m.Params) -> None:
        self.prm = prm
        self.engine: Engine | None = None
        self.last_minute: int | None = None
        self.meta: dict[str, Any] = {}
        self.mem: dict[str, Any] = {}
        self._saved: dict[str, Any] | None = None
        self._persisted = 0
        self._loaded = False

    async def load(self, factory: async_sessionmaker[AsyncSession]) -> None:
        if self._loaded:
            return
        async with factory() as session:
            row = await repo.load_state(session, repo.SHADOW_STATE_ID)
        if row is not None:
            self._adopt(*row)
        self._loaded = True

    def _adopt(self, state: dict[str, Any], last_minute: int) -> None:
        self.engine = Engine([], self.prm, use_pool=True)
        self._saved, self.last_minute = state, last_minute
        self.meta = dict(state[META])
        self.mem = dict(state.get("syms", {}))
        self._persisted = 0

    @property
    def started(self) -> bool:
        return self.engine is not None

    def held(self) -> set[str]:
        return held_names(self.mem)

    async def seed(
        self,
        factory: async_sessionmaker[AsyncSession],
        live_state: dict[str, Any],
        last_minute: int,
        now: datetime,
    ) -> bool:
        """Copy the live account, only while the live copy is flat. True when it started."""
        if held_names(live_state["syms"]):
            return False
        state = copy.deepcopy(live_state)
        state[META] = {
            "started_at": datetime.fromtimestamp((last_minute + 1) * 60, UTC).isoformat(),
            "start_equity": live_state["equity"],
        }
        async with factory() as session:
            await repo.save_state(session, state, last_minute, now, repo.SHADOW_STATE_ID)
            await session.commit()
        self._adopt(state, last_minute)
        return True

    async def run(
        self,
        factory: async_sessionmaker[AsyncSession],
        syms: Sequence[Sym],
        latest: int,
        max_catchup: int,
        now: datetime,
    ) -> dict[str, Any]:
        eng = self.engine
        assert eng is not None and self.last_minute is not None
        if latest <= self.last_minute:
            return {"equity": round(eng.equity, 2), "new_trades": 0}
        own = list(syms)
        held = self.held()
        missing = sorted(held - {sy.name for sy in own})
        plan = plan_replay(own, held, self.last_minute, latest, max_catchup)
        processed = max(self.last_minute, plan.target)
        saved, self._saved = self._saved, None
        notes = rebind(eng, own, saved, self.mem)
        replay_bars(eng, plan, latest)
        state = {**merged_state(eng, own, self.mem), META: self.meta}
        new = [repo.trade_row(t) for t in eng.trades[self._persisted :]]
        async with factory() as session:
            await repo.insert_shadow_trades(session, new)
            await repo.save_state(session, state, processed, now, repo.SHADOW_STATE_ID)
            await session.commit()
        self.last_minute = processed
        self._persisted = len(eng.trades)
        return {
            "equity": round(eng.equity, 2),
            "new_trades": len(new),
            "halted": eng.halted,
            "missing_held": missing,
            "behind": latest - processed,
            "data_gap": sorted(plan.gaps),
            "notes": notes[:3],
        }
