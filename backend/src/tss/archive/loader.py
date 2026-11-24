"""Read-only access to the archive (no MEXC calls, no writes)."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tss.archive.store import INTERVALS, KlineArchive
from tss.core.errors import ValidationError


async def load_rows(
    factory: async_sessionmaker[AsyncSession],
    symbol: str,
    interval: str,
    start: datetime | None,
    end: datetime | None,
) -> list[KlineArchive]:
    if interval not in INTERVALS:
        raise ValidationError("archive", "P6", "load_bars", f"unknown interval {interval}")
    stmt = select(KlineArchive).where(
        KlineArchive.symbol == symbol, KlineArchive.interval == interval
    )
    if start is not None:
        stmt = stmt.where(KlineArchive.open_time >= start)
    if end is not None:
        stmt = stmt.where(KlineArchive.open_time < end)
    async with factory() as session:
        return list((await session.execute(stmt.order_by(KlineArchive.open_time))).scalars())


async def ranked_pool(
    factory: async_sessionmaker[AsyncSession], exclude: set[str], hours: int = 24
) -> list[str]:
    """Archived symbols by 15m turnover over the last `hours` of archived data, highest first."""
    last = select(func.max(KlineArchive.open_time)).where(KlineArchive.interval == "15m")
    stmt = (
        select(KlineArchive.symbol, func.sum(KlineArchive.amount))
        .where(
            KlineArchive.interval == "15m",
            KlineArchive.open_time >= last.scalar_subquery() - timedelta(hours=hours),
        )
        .group_by(KlineArchive.symbol)
        .order_by(func.sum(KlineArchive.amount).desc())
    )
    async with factory() as session:
        return [s for s, _ in (await session.execute(stmt)).all() if s not in exclude]
