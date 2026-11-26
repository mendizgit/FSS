"""F16 MACD triple-divergence paper trader (dummy money, simulation only, no orders).

Spec: agent-kit/reference/STRATEGY_MACD_TRIPLE_DIVERGENCE.md. Runs every minute (+5 s) inside the
trading window (default 00:00-21:00 UTC). Each run:
1. pool = top `pool_size` USDT perpetuals by 24h turnover (public tickers, denylist applied);
   the spec movers gates (15m change, RVOL, turnover) pick the symbols to evaluate;
2. closed 1m / 15m / 1h bars are extended from the public kline endpoint (forming bar dropped);
3. the shared replay engine (domain/macd_engine.py, same code as the backtest) steps over the
   newly closed 1m bars: arm, fill, manage, exit, daily gates, blackouts. While a copy has a
   pending order or open position it waits for that symbol's missing bars and replays all of
   them; if they are older than the loaded history, the order ends as DATA_GAP;
4. closed trades and the engine state are saved, so a restart resumes mid-trade;
5. if enabled, a shadow copy with the session-open filter then runs on the same bars
   (agents/macd_books.py). It has its own state and trade table and never affects the live copy.
Order flow (spec §9) is not evaluated.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from tss.agents.base import PARTIAL, SKIPPED, SUCCESS, AgentResult, BaseAgent, Deps
from tss.agents.macd_books import (
    ShadowBook,
    drop_truncated,
    fresh_copy,
    held_names,
    merged_state,
    plan_replay,
    rebind,
    replay_bars,
)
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
        self.shadow: ShadowBook | None = None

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
            cooldown_stops=c.stop_cooldown,
            min_stop_pct=c.min_stop_pct,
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
        return held_names(self._mem)

    # -- shadow copy: every call is isolated so a failure cannot affect the live copy
    def _shadow_error(self, operation: str, exc: Exception) -> str:
        self.shadow = None  # drop half-updated memory; the next run reloads the saved state
        message = f"{type(exc).__name__}: {exc}"[:300]
        self.log.error(
            "shadow copy failed",
            component=self.name,
            phase="P7",
            op=operation,
            error=message,
        )
        return f"{self.name}/P7/{operation}: {message}"

    async def _load_shadow(self) -> str | None:
        cfg = self.deps.config.thresholds.macd_paper.shadow
        if not cfg.enabled:
            return None
        try:
            if self.shadow is None:
                prm = replace(self._params(), session_block_min=cfg.session_open_block_min)
                self.shadow = ShadowBook(prm)
            await self.shadow.load(self.deps.session_factory)
        except Exception as exc:  # the live copy must keep running
            return self._shadow_error("shadow_load", exc)
        return None

    def _build(self, name: str, prm: m.Params) -> Sym | None:
        sp, r = self.specs.get(name), self.rows.get(name, {})
        if sp is None or any(len(r.get(iv, [])) < MIN_BARS[iv] for iv in STEPS):
            return None
        ct = Contract(sp.tick, sp.size, sp.vol_unit, sp.min_vol, m.Fees(sp.maker, sp.taker))
        return build_sym(name, ct, r["1m"], r["15m"], r["1h"], prm, gates=True)

    async def _run_shadow(
        self,
        live_syms: list[Sym],
        gated: list[str],
        live_state: dict[str, Any],
        latest: int,
        now: datetime,
    ) -> dict[str, Any]:
        cfg = self.deps.config.thresholds.macd_paper
        assert self.shadow is not None
        try:
            if not self.shadow.started:
                assert self.last_minute is not None  # the minute live_state is current to
                started = await self.shadow.seed(
                    self.deps.session_factory, live_state, self.last_minute, now
                )
                return {"status": "started" if started else "waiting for a flat live account"}
            built = {sy.name: fresh_copy(sy) for sy in live_syms}
            syms: list[Sym] = []
            for name in sorted(set(gated) | self.shadow.held()):
                sy = built.get(name) or self._build(name, self.shadow.prm)
                if sy is not None:
                    syms.append(sy)
            return await self.shadow.run(
                self.deps.session_factory, syms, latest, cfg.max_catchup_minutes, now
            )
        except Exception as exc:  # the live results are already committed
            return {"error": self._shadow_error("shadow_run", exc)}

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
                and t.amount24 is not None
                and t.symbol in self.specs
                and not deny.is_denied(t.symbol, self.specs[t.symbol].zones)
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

    def _cold_15m(self, held: set[str], pool: list[str]) -> set[str]:
        """Held symbols outside the pool without enough 15m bars to be built (after a restart).
        They are loaded once. They are not refreshed afterwards, because stale 15m bars are what
        cancels a pending order in a symbol that has left the pool."""
        return {
            s
            for s in held - set(pool)
            if len(self.rows.get(s, {}).get("15m", [])) < MIN_BARS["15m"]
        }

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
        shadow_load_error = await self._load_shadow()
        shadow_held = self.shadow.held() if self.shadow is not None else set()
        if not self._in_window(now) and not self._held() and not shadow_held:
            return AgentResult(status=SKIPPED, meta={"reason": "outside trading window"})
        latest = int(latest_closed_open(now, STEPS["1m"][1]).timestamp()) // 60
        if self.last_minute is not None and latest <= self.last_minute:
            return AgentResult(status=SKIPPED, meta={"reason": "bar already processed"})

        failed: dict[str, str] = {}
        sem = asyncio.Semaphore(cfg.concurrency)
        await self._refresh_specs(now)
        pool = await self._pool(cfg.pool_size)
        cold = sorted(self._cold_15m(self._held(), pool))
        await asyncio.gather(*(self._extend(s, "15m", now, sem, failed) for s in [*pool, *cold]))
        gated = [s for s in pool if self._gated(s)]
        active = sorted(set(gated) | self._held())
        await asyncio.gather(
            *(self._extend(s, iv, now, sem, failed) for s in active for iv in ("1m", "1h"))
        )
        # symbols only the shadow holds: their failures do not count against the live copy
        shadow_only = shadow_held - set(active)
        shadow_failed: dict[str, str] = {}
        shadow_cold = self._cold_15m(shadow_only, pool)
        await asyncio.gather(
            *(
                self._extend(s, iv, now, sem, shadow_failed)
                for s in shadow_only
                for iv in STEPS
                if iv != "15m" or s in shadow_cold
            )
        )

        drop_truncated(self.rows, self._held(), self.last_minute, latest, KEEP["1m"])
        if self.shadow is not None:
            drop_truncated(
                self.rows, self.shadow.held(), self.shadow.last_minute, latest, KEEP["1m"]
            )

        prm = eng.prm
        syms: list[Sym] = []
        missing_held: list[str] = []
        held = self._held()
        for name in active:
            sy = self._build(name, prm)
            if sy is None:
                if name in held:
                    missing_held.append(name)
                continue
            syms.append(sy)
        plan = plan_replay(syms, held, self.last_minute, latest, cfg.max_catchup_minutes)
        processed = plan.target if self.last_minute is None else max(self.last_minute, plan.target)
        notes = self._rebind(eng, syms)
        replay_bars(eng, plan, latest)
        self.last_minute = processed
        behind = latest - processed
        if behind or plan.gaps:
            self.log.warning(
                "paper copy waiting for bars" if behind else "unrecoverable 1m bars",
                component=self.name,
                phase="P7",
                op="replay",
                minutes_behind=behind,
                data_gap=sorted(plan.gaps),
            )

        state = merged_state(eng, syms, self._mem)
        new = [repo.trade_row(t) for t in eng.trades[self.persisted :]]
        async with self.deps.session_factory() as session:
            await repo.insert_trades(session, new)
            await repo.save_state(session, state, processed, now)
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
        shadow: dict[str, Any] | None = None
        if shadow_load_error is not None:
            shadow = {"error": shadow_load_error}
        elif self.shadow is not None:
            shadow = await self._run_shadow(syms, gated, state, latest, now)
        shadow_bad = shadow is not None and any(
            shadow.get(k) for k in ("error", "missing_held", "behind", "data_gap")
        )
        return AgentResult(
            status=PARTIAL
            if failed or missing_held or behind or plan.gaps or shadow_bad
            else SUCCESS,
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
                "behind": behind,
                "data_gap": sorted(plan.gaps),
                "failed": dict(list(failed.items())[:5]),
                "shadow": shadow,
                "shadow_failed": dict(list(shadow_failed.items())[:5]),
            },
        )

    def _rebind(self, eng: Engine, syms: list[Sym]) -> list[str]:
        """Re-attach orders/positions; on the first run after a restart they come from the DB."""
        saved, self._loaded = self._loaded, None
        return rebind(eng, syms, saved, self._mem)
