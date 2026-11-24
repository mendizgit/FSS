"""Backfill / check the market-data archive (public MEXC kline endpoint only).

  uv run python scripts/backfill_archive.py --limit 3     # try a few symbols first
  uv run python scripts/backfill_archive.py               # full pool from config
  uv run python scripts/backfill_archive.py --check       # gap report only, no MEXC calls

The database `archive.database` (default tss_archive) must exist; the table is created here.
Resumable and idempotent: re-run any time to continue or top up.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys

from tss.agents.archive import select_pool
from tss.archive import store
from tss.archive.sync import sync_symbol
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import HOST as FUTURES_HOST
from tss.clients.mexc_futures import MexcFuturesClient
from tss.core.errors import DataSourceError
from tss.core.settings import load_config_or_exit
from tss.core.time import utc_now
from tss.db.session import create_engine, create_session_factory


async def check(factory: object) -> int:
    async with factory() as session:  # type: ignore[operator]
        rows = await store.gap_report(session)
    if not rows:
        print("archive is empty")
        return 1
    bad = [r for r in rows if r.missing > 0]
    print(f"{len({r.symbol for r in rows})} symbols, {len(rows)} series, {len(bad)} with gaps")
    for r in bad:
        print(f"  gap  {r.symbol:<18} {r.interval:<3} bars={r.bars} missing={r.missing}")
    for interval in store.INTERVALS:
        sub = [r for r in rows if r.interval == interval]
        if sub:
            first = min(r.first for r in sub)
            bars = sum(r.bars for r in sub)
            print(f"  {interval:<3} series={len(sub)} bars={bars} earliest={first:%Y-%m-%d}")
    return 0


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="only the first N pool symbols")
    ap.add_argument("--check", action="store_true", help="gap report only")
    args = ap.parse_args()

    cfg = load_config_or_exit()
    acfg = cfg.thresholds.archive
    engine = store.create_archive_engine(cfg.settings, acfg.database)
    await store.ensure_schema(engine)
    factory = store.create_archive_session_factory(engine)
    if args.check:
        code = await check(factory)
        await engine.dispose()
        return code

    http = HttpClient({FUTURES_HOST: cfg.thresholds.mexc.max_requests_per_second})
    client = MexcFuturesClient(http)
    main_engine = create_engine(cfg.settings)
    pool = await select_pool(
        create_session_factory(main_engine), cfg.thresholds.universe.quote_asset, acfg.pool_size
    )
    if args.limit:
        pool = pool[: args.limit]
    now = utc_now()
    sem = asyncio.Semaphore(acfg.concurrency)
    done = 0
    failed: list[str] = []

    async def one(symbol: str) -> None:
        nonlocal done
        async with sem:
            n = 0
            try:
                for interval in acfg.intervals:
                    n += await sync_symbol(
                        client, factory, symbol, interval, now, acfg.backfill_days
                    )
            except DataSourceError as exc:
                failed.append(f"{symbol}: {exc.message}")
            done += 1
            print(f"[{done}/{len(pool)}] {symbol} bars={n}", flush=True)

    try:
        await asyncio.gather(*(one(s) for s in pool))
    finally:
        await http.aclose()
        await main_engine.dispose()
    print(f"done: {len(pool) - len(failed)} ok, {len(failed)} failed")
    for f in failed:
        print("  FAILED", f)
    code = await check(factory)
    await engine.dispose()
    return 1 if failed else code


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(main()))
