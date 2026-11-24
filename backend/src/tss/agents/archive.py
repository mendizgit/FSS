"""F15 Archive: keeps closed 5m/15m/1h/4h bars of the liquid pool in the `tss_archive` database.

Runs every 15 minutes. Pool = top `pool_size` active USDT perpetuals by 24h turnover (denylist
applied) plus every symbol already archived, so history never shrinks. Only closed bars are
stored; each (symbol, interval) resumes from its newest stored bar, so a missed run is caught
up on the next one and the first run backfills `backfill_days`.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tss.agents.base import PARTIAL, SKIPPED, SUCCESS, AgentResult, BaseAgent, Deps
from tss.archive import store
from tss.archive.sync import sync_symbol
from tss.core.errors import DataSourceError
from tss.db.repositories import contracts as contracts_repo
from tss.db.repositories import market as market_repo


async def select_pool(
    factory: async_sessionmaker[AsyncSession], quote: str, size: int
) -> list[str]:
    """Top `size` active perpetuals of the quote asset by 24h turnover (main database)."""
    async with factory() as session:
        contracts = [
            c for c in await contracts_repo.active_contracts(session) if c.quote_coin == quote
        ]
        snaps = await market_repo.latest_snapshots(session, [c.symbol for c in contracts])
    ranked = sorted(
        (s for s in snaps.values() if s.fut_amount24 is not None),
        key=lambda s: s.fut_amount24 or 0.0,
        reverse=True,
    )
    return [s.symbol for s in ranked[:size]]


class ArchiveAgent(BaseAgent):
    name = "archive"
    critical = False

    def __init__(self, deps: Deps) -> None:
        super().__init__(deps)
        self._engine: AsyncEngine | None = None
        self._factory: async_sessionmaker[AsyncSession] | None = None

    async def _archive(self) -> async_sessionmaker[AsyncSession]:
        if self._factory is None:
            cfg = self.deps.config.thresholds.archive
            self._engine = store.create_archive_engine(self.deps.config.settings, cfg.database)
            await store.ensure_schema(self._engine)
            self._factory = store.create_archive_session_factory(self._engine)
        return self._factory

    async def run(self, cycle_id: uuid.UUID, now: datetime) -> AgentResult:
        cfg = self.deps.config.thresholds.archive
        if not cfg.enabled:
            return AgentResult(status=SKIPPED, meta={"reason": "disabled"})
        factory = await self._archive()
        quote = self.deps.config.thresholds.universe.quote_asset
        pool = await select_pool(self.deps.session_factory, quote, cfg.pool_size)
        async with factory() as session:
            known = await store.archived_symbols(session)
        symbols = sorted(set(pool) | set(known) if cfg.keep_known else set(pool))
        failed: dict[str, str] = {}
        sem = asyncio.Semaphore(cfg.concurrency)
        total = 0

        async def one(symbol: str) -> None:
            nonlocal total
            async with sem:
                for interval in cfg.intervals:
                    try:
                        total += await sync_symbol(
                            self.deps.futures, factory, symbol, interval, now, cfg.backfill_days
                        )
                    except DataSourceError as exc:
                        failed[f"{symbol}/{interval}"] = exc.message
                        return  # next run resumes this symbol

        await asyncio.gather(*(one(s) for s in symbols))
        return AgentResult(
            status=PARTIAL if failed else SUCCESS,
            rows_in=len(symbols),
            rows_out=total,
            meta={
                "pool": len(pool),
                "symbols": len(symbols),
                "failed": dict(list(failed.items())[:10]),
            },
        )
