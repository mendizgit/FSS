"""Archive sync: fetch closed bars from MEXC (public kline endpoint) and store them.

Resumes from the newest stored bar of each (symbol, interval); the first run backfills
`backfill_days`. The forming bar is never stored.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tss.archive import store
from tss.clients.mexc_futures import MexcFuturesClient
from tss.core.errors import ValidationError

COMPONENT = "archive"
PHASE = "P6"
MAX_BARS_PER_CALL = 1900  # MEXC returns at most 2000 bars per call
# MEXC serves only about 30 days of 1m bars (45 days returns nothing); clamp the first backfill
MAX_BACKFILL_DAYS = {"1m": 29}


def floor_to_step(ts: datetime, step: timedelta) -> datetime:
    """Round down to the bar grid (MEXC bars are aligned to the UTC epoch)."""
    seconds = int(step.total_seconds())
    return datetime.fromtimestamp(int(ts.timestamp()) // seconds * seconds, tz=ts.tzinfo)


def latest_closed_open(now: datetime, step: timedelta) -> datetime:
    """open_time of the newest bar that is closed at `now`."""
    return floor_to_step(now, step) - step


def windows(
    start: datetime, last: datetime, step: timedelta, max_bars: int = MAX_BARS_PER_CALL
) -> Iterator[tuple[datetime, datetime]]:
    """Request windows [a, b] (open times, inclusive) that cover start..last in <= max_bars each."""
    a = start
    while a <= last:
        b = min(a + step * (max_bars - 1), last)
        yield a, b
        a = b + step


async def sync_symbol(
    client: MexcFuturesClient,
    factory: async_sessionmaker[AsyncSession],
    symbol: str,
    interval: str,
    now: datetime,
    backfill_days: int,
) -> int:
    """Store the closed bars missing for one symbol and interval. Returns bars fetched."""
    if interval not in store.INTERVALS:
        raise ValidationError(COMPONENT, PHASE, "sync_symbol", f"unknown interval {interval}")
    code, step = store.INTERVALS[interval]
    last = latest_closed_open(now, step)
    async with factory() as session:
        stored = await store.last_open_time(session, symbol, interval)
    start = (
        stored + step
        if stored is not None
        else floor_to_step(
            now
            - timedelta(days=min(backfill_days, MAX_BACKFILL_DAYS.get(interval, backfill_days))),
            step,
        )
    )
    fetched = 0
    for a, b in windows(start, last, step):
        klines = await client.klines(symbol, code, a, b)
        rows = [
            {
                "symbol": symbol,
                "interval": interval,
                "open_time": k.open_time,
                "open": k.open,
                "high": k.high,
                "low": k.low,
                "close": k.close,
                "volume": k.volume,
                "amount": k.amount,
            }
            for k in klines
            if k.open_time + step <= now  # closed bars only
        ]
        if rows:
            async with factory() as session:
                fetched += await store.insert_bars(session, rows)
                await session.commit()
    return fetched
