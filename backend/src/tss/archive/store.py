"""Archive database: one append-only table of closed klines (separate `tss_archive` database)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import DateTime, Float, MetaData, String, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from tss.core.settings import Settings

# archive interval -> (MEXC futures interval code, bar length)
INTERVALS: dict[str, tuple[str, timedelta]] = {
    "1m": ("Min1", timedelta(minutes=1)),  # MEXC serves ~30 d of 1m history only
    "5m": ("Min5", timedelta(minutes=5)),
    "15m": ("Min15", timedelta(minutes=15)),
    "1h": ("Min60", timedelta(hours=1)),
    "4h": ("Hour4", timedelta(hours=4)),
}
INSERT_BATCH = 1000


class ArchiveBase(DeclarativeBase):
    metadata = MetaData()


class KlineArchive(ArchiveBase):
    """One closed bar. open_time is UTC; amount is turnover in USDT; NULL = source gave no value."""

    __tablename__ = "kline_archive"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    interval: Mapped[str] = mapped_column(String(3), primary_key=True)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)


@dataclass(frozen=True)
class GapRow:
    symbol: str
    interval: str
    bars: int
    first: datetime
    last: datetime
    missing: int  # bars absent between first and last


def archive_url(settings: Settings, database: str, host: str | None = None) -> str:
    """The main DATABASE_URL pointed at the archive database (the URL is never printed)."""
    url = make_url(settings.database_url.get_secret_value()).set(database=database)
    if host:
        url = url.set(host=host, port=5432)
    return url.render_as_string(hide_password=False)


def create_archive_engine(
    settings: Settings, database: str, host: str | None = None
) -> AsyncEngine:
    return create_async_engine(
        archive_url(settings, database, host),
        pool_pre_ping=True,
        connect_args={"server_settings": {"timezone": "UTC"}},
    )


def create_archive_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def ensure_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(ArchiveBase.metadata.create_all)


async def last_open_time(session: AsyncSession, symbol: str, interval: str) -> datetime | None:
    stmt = select(func.max(KlineArchive.open_time)).where(
        KlineArchive.symbol == symbol, KlineArchive.interval == interval
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def archived_symbols(session: AsyncSession) -> list[str]:
    return list((await session.execute(select(KlineArchive.symbol).distinct())).scalars())


async def insert_bars(session: AsyncSession, rows: Sequence[dict[str, Any]]) -> int:
    """Idempotent insert (existing bars are left untouched). Returns the rows offered."""
    for i in range(0, len(rows), INSERT_BATCH):
        stmt = insert(KlineArchive).values(list(rows[i : i + INSERT_BATCH]))
        await session.execute(stmt.on_conflict_do_nothing())
    return len(rows)


async def gap_report(session: AsyncSession) -> list[GapRow]:
    stmt = (
        select(
            KlineArchive.symbol,
            KlineArchive.interval,
            func.count(),
            func.min(KlineArchive.open_time),
            func.max(KlineArchive.open_time),
        )
        .group_by(KlineArchive.symbol, KlineArchive.interval)
        .order_by(KlineArchive.symbol, KlineArchive.interval)
    )
    out: list[GapRow] = []
    for symbol, interval, n, first, last in (await session.execute(stmt)).all():
        step = INTERVALS[interval][1]
        expected = int((last - first) / step) + 1
        out.append(GapRow(symbol, interval, n, first, last, expected - n))
    return out
