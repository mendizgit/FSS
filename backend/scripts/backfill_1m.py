"""Bounded 1m (+ top-up) backfill of the archive for the MACD triple-divergence backtest.

  uv run python scripts/backfill_1m.py --db-host <tss-db-1 ip> --pool 50 --days 30

Public MEXC kline endpoint only. Pool = top N archived symbols by 15m turnover over the last
`--rank-days` of archived data (denylist applied). Resumable and idempotent.
Native `uv run` reaches tss-db-dev, so pass the tss-db-1 address with --db-host:
  docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' tss-db-1
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys

from tss.archive import loader, store
from tss.archive.sync import sync_symbol
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import HOST as FUTURES_HOST
from tss.clients.mexc_futures import MexcFuturesClient
from tss.core.errors import DataSourceError
from tss.core.settings import load_config_or_exit
from tss.core.time import utc_now


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--pool", type=int, default=50)
    ap.add_argument("--days", type=int, default=30, help="1m backfill window (MEXC max ~30)")
    ap.add_argument("--rank-days", type=int, default=30)
    ap.add_argument("--intervals", default="1m,15m,1h")
    args = ap.parse_args()

    cfg = load_config_or_exit()
    acfg = cfg.thresholds.archive
    engine = store.create_archive_engine(cfg.settings, acfg.database, args.db_host)
    await store.ensure_schema(engine)
    factory = store.create_archive_session_factory(engine)
    deny = cfg.denylist
    ranked = await loader.ranked_pool(factory, set(), hours=args.rank_days * 24)
    pool = [s for s in ranked if not deny.is_denied(s)][: args.pool]
    print(f"pool={len(pool)} intervals={args.intervals} days={args.days}", flush=True)

    http = HttpClient({FUTURES_HOST: cfg.thresholds.mexc.max_requests_per_second})
    client = MexcFuturesClient(http)
    now = utc_now()
    sem = asyncio.Semaphore(acfg.concurrency)
    done = 0
    failed: list[str] = []

    async def one(symbol: str) -> None:
        nonlocal done
        async with sem:
            n = 0
            try:
                for interval in args.intervals.split(","):
                    n += await sync_symbol(client, factory, symbol, interval, now, args.days)
            except DataSourceError as exc:
                failed.append(f"{symbol}: {exc.message}")
            done += 1
            print(f"[{done}/{len(pool)}] {symbol} bars={n}", flush=True)

    try:
        await asyncio.gather(*(one(s) for s in pool))
    finally:
        await http.aclose()
        await engine.dispose()
    print(f"done: {len(pool) - len(failed)} ok, {len(failed)} failed")
    for f in failed:
        print("  FAILED", f)
    return 1 if failed else 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(main()))
