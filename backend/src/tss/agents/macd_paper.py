"""F16 MACD triple-divergence paper trader (dummy money, simulation only, no orders).

Spec: agent-kit/reference/STRATEGY_MACD_TRIPLE_DIVERGENCE.md. Runs every minute (+5 s) inside the
trading window (default 00:00-21:00 UTC). Each run:
1. pool = top `pool_size` USDT perpetuals by 24h turnover (public tickers, denylist applied);
   the spec movers gates (15m change, RVOL, turnover) pick the symbols to evaluate;
2. closed 1m / 15m / 1h bars are extended from the public kline endpoint (forming bar dropped);
3. the shared replay engine (domain/macd_engine.py, same code as the backtest) steps over the
   newly closed 1m bars: arm, fill, manage, exit, daily gates, blackouts;
4. closed trades and the engine state are saved, so a restart resumes mid-trade.
Order flow (spec §9) is not evaluated.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from tss.agents.base import PARTIAL, SKIPPED, SUCCESS, AgentResult, BaseAgent, Deps
from tss.archive.sync import latest_closed_open, windows
from tss.clients.mexc_futures import ContractSpec
from tss.core.errors import DataSourceError
from tss.db.repositories import macd_paper as repo
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import Contract, Engine, Sym, build_sym, pool_flags

STEPS: dict[str, tuple[str, timedelta]] = {
    "1m": ("Min1", timedelta(minutes=1)),
    "15m": ("Min15", timedelta(minutes=15)),
    "1h": ("Min60", timedelta(hours=1)),
}
KEEP = {"1m": 1500, "15m": 400, "1h": 1500}  # rows kept per symbol and interval
MIN_BARS = {"1m": 400, "15m": 200, "1h": 300}  # below this a symbol is not evaluated
SPEC_REFRESH = timedelta(hours=6)

Row = tuple[datetime, float, float, float, float, float, float]  # t, o, h, l, c, vol, amount


class MacdPaperAgent(BaseAgent):
    name = "macd_paper"
    critical = False

    def __init__(self, deps: Deps) -> None:
        super().__init__(deps)
        self.engine: Engine | None = None
        self.rows: dict[str, dict[str, list[Row]]] = {}
        self.specs: dict[str, ContractSpec] = {}
        self.specs_at: datetime | None = None
        self.last_minute: int | None = None
        self.persisted = 0
        self._loaded: dict[str, Any] | None = None  # state read from the DB on the first run
        self._gate: dict[str, tuple[datetime, bool]] = {}
        self._mem: dict[str, Any] = {}  # per-symbol orders/entries, kept while a symbol is idle

    # -- setup
    def _params(self) -> m.Params:
        c = self.deps.config.thresholds.macd_paper
        return replace(
            m.Params(),
            start_capital=c.start_balance_usdt,
            max_leverage=c.max_leverage,
            slippage_ticks=c.slippage_ticks,
            require_level=c.require_level,
            runner_mode=c.runner_mode,
            blackouts_utc=m.window_blackouts_min(*c.window_utc_minutes()),
            daily_profit_usdt=c.daily_profit_usdt,
            daily_loss_pct=c.daily_loss_pct,
            day_offset_min=c.window_utc_minutes()[0],
        )

    async def _start(self) -> None:
        self.engine = Engine([], self._params(), use_pool=True)
        async with self.deps.session_factory() as session:
            saved = await repo.load_state(session)
        if saved is not None:
            self._loaded, self.last_minute = saved
            self._mem = dict(self._loaded.get("syms", {}))
            self.log.info(
                "paper state restored",
                component=self.name,
                phase="P7",
                op="start",
                equity=round(self._loaded["equity"], 2),
                last_minute=self.last_minute,
            )

    def _in_window(self, now: datetime) -> bool:
        c = self.deps.config.thresholds.macd_paper
        return c.in_window(now.hour * 60 + now.minute)

    def _held(self) -> set[str]:
        """Symbols with a pending order or an open position (always evaluated)."""
        return {n for n, d in self._mem.items() if d.get("arm") or d.get("pos")}

    # -- data
    async def _refresh_specs(self, now: datetime) -> None:
        if self.specs and self.specs_at and now - self.specs_at < SPEC_REFRESH:
            return
        self.specs = await self.deps.futures.contract_specs()
        self.specs_at = now

    async def _pool(self, size: int) -> list[str]:
        quote = self.deps.config.thresholds.universe.quote_asset
        deny = self.deps.config.denylist
        ranked = sorted(
            (
                t
                for t in await self.deps.futures.tickers()
                if t.symbol.endswith(f"_{quote}")
                and not deny.is_denied(t.symbol)
                and t.amount24 is not None
                and t.symbol in self.specs
            ),
            key=lambda t: t.amount24 or 0.0,
            reverse=True,
        )
        return [t.symbol for t in ranked[:size]]

    async def _extend(
        self,
        symbol: str,
        interval: str,
        now: datetime,
        sem: asyncio.Semaphore,
        failed: dict[str, str],
    ) -> None:
        code, step = STEPS[interval]
        rows = self.rows.setdefault(symbol, {}).setdefault(interval, [])
        closed = latest_closed_open(now, step)
        oldest_ok = closed - step * (KEEP[interval] - 1)
        if rows and rows[-1][0] + step < oldest_ok:
            rows.clear()  # idle for longer than the window: reload instead of a long catch-up
        start = rows[-1][0] + step if rows else oldest_ok
        if start > closed:
            return
        fetched: list[Row] = []
        async with sem:
            try:
                for a, b in windows(start, closed, step):
                    for k in await self.deps.futures.klines(symbol, code, a, b):
                        if k.open_time + step <= now:  # closed bars only
                            fetched.append(
                                (
                                    k.open_time,
                                    k.open,
                                    k.high,
                                    k.low,
                                    k.close,
                                    k.volume or 0.0,
                                    k.amount or 0.0,
                                )
                            )
            except DataSourceError as exc:
                failed[f"{symbol}/{interval}"] = exc.message
                return
        rows.extend(sorted(fetched))
        del rows[: -KEEP[interval]]

    def _gated(self, symbol: str) -> bool:
        r15 = self.rows.get(symbol, {}).get("15m", [])
        if len(r15) < MIN_BARS["15m"]:
            return False
        last = r15[-1][0]
        cached = self._gate.get(symbol)
        if cached is None or cached[0] != last:
            cached = (last, pool_flags(r15, True)[-1])
            self._gate[symbol] = cached
        return cached[1]

    # -- run
    async def run(self, cycle_id: uuid.UUID, now: datetime) -> AgentResult:
        cfg = self.deps.config.thresholds.macd_paper
        if not cfg.enabled:
            return AgentResult(status=SKIPPED, meta={"reason": "disabled"})
        if self.engine is None:
            await self._start()
        assert self.engine is not None
        eng = self.engine
        if not self._in_window(now) and not self._held():
            return AgentResult(status=SKIPPED, meta={"reason": "outside trading window"})
        latest = int(latest_closed_open(now, STEPS["1m"][1]).timestamp()) // 60
        if self.last_minute is not None and latest <= self.last_minute:
            return AgentResult(status=SKIPPED, meta={"reason": "bar already processed"})

        failed: dict[str, str] = {}
        sem = asyncio.Semaphore(cfg.concurrency)
        await self._refresh_specs(now)
        pool = await self._pool(cfg.pool_size)
        await asyncio.gather(*(self._extend(s, "15m", now, sem, failed) for s in pool))
        gated = [s for s in pool if self._gated(s)]
        active = sorted(set(gated) | self._held())
        await asyncio.gather(
            *(self._extend(s, iv, now, sem, failed) for s in active for iv in ("1m", "1h"))
        )

        prm = eng.prm
        syms: list[Sym] = []
        missing_held: list[str] = []
        for name in active:
            sp, r = self.specs.get(name), self.rows.get(name, {})
            if sp is None or any(len(r.get(iv, [])) < MIN_BARS[iv] for iv in STEPS):
                if name in self._held():
                    missing_held.append(name)
                continue
            ct = Contract(sp.tick, sp.size, sp.vol_unit, sp.min_vol, m.Fees(sp.maker, sp.taker))
            syms.append(build_sym(name, ct, r["1m"], r["15m"], r["1h"], prm, gates=True))
        notes = self._rebind(eng, syms)

        first = (
            latest
            if self.last_minute is None
            else max(self.last_minute + 1, latest - cfg.max_catchup_minutes + 1)
        )
        for mm in range(first, latest + 1):
            # no new arms while a held symbol's data could not be loaded (concurrency unknown)
            eng.step(mm, detect=(mm == latest and not missing_held))
        self.last_minute = latest

        base = eng.dump_state()
        loaded = {sy.name for sy in syms}
        for name in loaded - set(base["syms"]):
            self._mem.pop(name, None)
        self._mem.update(base["syms"])
        state = {**base, "syms": dict(self._mem)}
        new = [repo.trade_row(t) for t in eng.trades[self.persisted :]]
        async with self.deps.session_factory() as session:
            await repo.insert_trades(session, new)
            await repo.save_state(session, state, latest, now)
            await session.commit()
        self.persisted = len(eng.trades)
        for t in eng.trades[-len(new) :] if new else []:
            self.log.info(
                "paper trade closed",
                component=self.name,
                phase="P7",
                op="close",
                symbol=t["symbol"],
                reason=t["reason"],
                pnl=round(t["net"], 3),
            )
        return AgentResult(
            status=PARTIAL if failed or missing_held else SUCCESS,
            rows_in=len(pool),
            rows_out=len(new),
            meta={
                "pool": len(pool),
                "gated": len(gated),
                "active": len(syms),
                "equity": round(eng.equity, 2),
                "halted": eng.halted,
                "notes": notes[:5],
                "missing_held": missing_held,
                "failed": dict(list(failed.items())[:5]),
            },
        )

    def _rebind(self, eng: Engine, syms: list[Sym]) -> list[str]:
        """Swap in freshly built symbol arrays and re-attach orders/positions by epoch-minute."""
        if self._loaded is not None:  # first run after a restart: the account comes from the DB
            base, self._loaded = self._loaded, None
        else:
            base = eng.dump_state()
            for sy in eng.syms:  # a symbol with nothing left to remember is forgotten
                if sy.name not in base["syms"]:
                    self._mem.pop(sy.name, None)
            self._mem.update(base["syms"])
        eng.syms = syms
        eng.pos_sym = None
        loaded = {sy.name for sy in syms}
        mem = {n: d for n, d in self._mem.items() if n in loaded}
        return eng.restore_state({**base, "syms": mem})
