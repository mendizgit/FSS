"""Shadow-copy acceptance: the real MacdPaperAgent replayed minute by minute on archived bars
against a throwaway database (created and dropped here).

Checks: (1) live trades and final live equity are identical with the shadow off and on, with
restarts; (2) with the filter forced off, the shadow equals the live copy from its start;
(3) with the filter on, no shadow entry comes from a setup armed inside the window.
Market data: tss_archive (read-only) + today's public contract specs. No secrets are printed.

Run: uv run python scripts/simulate_macd_shadow.py --db-host <tss-db-1 ip> [--hours 20]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from bisect import bisect_left, bisect_right
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import select, text

import simulate_failures as sf
from tss.agents.base import Deps
from tss.agents.macd_paper import MacdPaperAgent
from tss.archive import store
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import ContractSpec, MexcFuturesClient
from tss.clients.models import FuturesTicker, Kline
from tss.core.settings import AppConfig, load_config_or_exit
from tss.db.models import MacdPaperState, MacdPaperTrade, MacdShadowTrade
from tss.db.session import create_engine, create_session_factory

CODES = {"Min1": "1m", "Min15": "15m", "Min60": "1h"}
check = sf.check
Rows = dict[tuple[str, str], tuple[list[datetime], list[tuple[Any, ...]]]]


class ArchiveFutures:
    """Public futures client look-alike serving archived bars as of `now`."""

    def __init__(self, rows: Rows, specs: dict[str, ContractSpec]) -> None:
        self.rows, self.specs = rows, specs
        self.now = datetime.now(UTC)

    async def contract_specs(self) -> dict[str, ContractSpec]:
        return self.specs

    async def tickers(self) -> list[FuturesTicker]:
        out = []
        for (sym, itv), (times, rows) in self.rows.items():
            if itv != "15m":
                continue
            b = bisect_right(times, self.now - timedelta(minutes=15))
            if b:
                amount = sum(r[6] or 0.0 for r in rows[max(0, b - 96) : b])
                out.append(FuturesTicker(symbol=sym, amount24=amount))
        return out

    async def klines(self, symbol: str, code: str, start: datetime, end: datetime) -> list[Kline]:
        times, rows = self.rows.get((symbol, CODES[code]), ([], []))
        keys = ("open_time", "open", "high", "low", "close", "volume", "amount")
        return [
            Kline(**dict(zip(keys, r, strict=True)))
            for r in rows[bisect_left(times, start) : bisect_right(times, min(end, self.now))]
        ]


async def load_rows(cfg: AppConfig, host: str, start: datetime, end: datetime) -> Rows:
    engine = store.create_archive_engine(cfg.settings, cfg.thresholds.archive.database, host)
    factory = store.create_archive_session_factory(engine)
    k = store.KlineArchive
    out: Rows = {}
    for itv, back in (("1m", 3), ("15m", 6), ("1h", 70)):
        stmt = (
            select(k.symbol, k.open_time, k.open, k.high, k.low, k.close, k.volume, k.amount)
            .where(k.interval == itv, k.open_time >= start - timedelta(days=back))
            .where(k.open_time < end)
            .order_by(k.symbol, k.open_time)
        )
        async with factory() as session:
            for row in (await session.execute(stmt)).all():
                times, rows = out.setdefault((row[0], itv), ([], []))
                times.append(row[1])
                rows.append(tuple(row[1:]))
    await engine.dispose()
    return out


def with_shadow(cfg: AppConfig, enabled: bool) -> AppConfig:
    mp = cfg.thresholds.macd_paper
    mp = mp.model_copy(update={"shadow": mp.shadow.model_copy(update={"enabled": enabled})})
    return AppConfig(
        settings=cfg.settings,
        thresholds=cfg.thresholds.model_copy(update={"macd_paper": mp}),
        denylist=cfg.denylist,
        news_sources=cfg.news_sources,
    )


def trade_key(t: Any) -> tuple[Any, ...]:
    return (t.symbol, t.side, t.entry_at, t.exit_at, t.exit_reason, round(t.pnl_usdt, 6))


async def replay(
    cfg: AppConfig,
    factory: Any,
    futures: ArchiveFutures,
    start: datetime,
    minutes: int,
    shadow: bool,
    block_off: bool = False,
) -> dict[str, Any]:
    async with factory() as s:
        await s.execute(text("TRUNCATE macd_paper_trades, macd_shadow_trades, macd_paper_state"))
        await s.commit()
    deps = Deps(
        with_shadow(cfg, shadow), factory, cast(MexcFuturesClient, futures), cast(Any, None)
    )
    agent = MacdPaperAgent(deps)
    errors: list[str] = []
    stalled = {"live": 0, "shadow": 0}  # runs with a held symbol missing (no new setups)
    for step in range(minutes):
        if step and step % 180 == 0:
            agent = MacdPaperAgent(deps)  # simulated worker restart
        futures.now = start + timedelta(minutes=step, seconds=5)
        if block_off and agent.shadow is None:
            agent_any = cast(Any, agent)
            await agent_any._load_shadow()
            assert agent.shadow is not None
            agent.shadow.prm = replace(agent.shadow.prm, session_block_min=0)
            if agent.shadow.engine is not None:
                agent.shadow.engine.prm = agent.shadow.prm
        res = await agent.run(uuid.uuid4(), futures.now)
        info = res.meta.get("shadow") or {}
        stalled["live"] += bool(res.meta.get("missing_held"))
        stalled["shadow"] += bool(info.get("missing_held"))
        if info.get("error"):
            errors.append(info["error"])
    async with factory() as s:
        live = list(
            (await s.execute(select(MacdPaperTrade).order_by(MacdPaperTrade.entry_at))).scalars()
        )
        sh = list(
            (await s.execute(select(MacdShadowTrade).order_by(MacdShadowTrade.entry_at))).scalars()
        )
        states = {r.id: r.state for r in (await s.execute(select(MacdPaperState))).scalars()}
    return {"live": live, "shadow": sh, "states": states, "errors": errors, "stalled": stalled}


def report(run: dict[str, Any], cfg: AppConfig) -> None:
    offset = timedelta(minutes=cfg.thresholds.macd_paper.window_utc_minutes()[0])
    for name, key, sid in (("live", "live", 1), ("shadow", "shadow", 2)):
        days: dict[str, list[float]] = {}
        for t in run[key]:
            days.setdefault(f"{t.entry_at - offset:%d %b}", []).append(t.pnl_usdt)
        state = run["states"][sid]
        print(f"DIAG {name} stalled runs {run['stalled'][name]} halt_days {state['halt_days']}")
        for day, pnl in sorted(days.items()):
            print(f"DIAG {name} {day}: {len(pnl)} trades {sum(pnl):+.2f}")
        skips = {k: v for k, v in state["skips"].items() if k in ("SESSION_OPEN", "CONCURRENCY")}
        print(f"DIAG {name} skips {skips}")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--start", default="2026-11-24T23:30:00+00:00")
    ap.add_argument("--hours", type=float, default=19.0)
    ap.add_argument("--diagnose", action="store_true", help="filter-on run only, per-day report")
    args = ap.parse_args()
    cfg = load_config_or_exit()
    start = datetime.fromisoformat(args.start)
    minutes = int(args.hours * 60)
    http = HttpClient({"contract.mexc.com": cfg.thresholds.mexc.max_requests_per_second})
    try:
        specs = await MexcFuturesClient(http).contract_specs()
    finally:
        await http.aclose()
    rows = await load_rows(cfg, args.db_host, start, start + timedelta(minutes=minutes + 5))
    futures = ArchiveFutures(rows, specs)
    base_url = cfg.settings.database_url.get_secret_value()
    sim_url = await sf.make_sim_db(base_url)
    engine = create_engine(sf.sim_config(cfg, sim_url).settings)
    factory = create_session_factory(engine)
    try:
        if args.diagnose:
            report(await replay(cfg, factory, futures, start, minutes, shadow=True), cfg)
            return 0
        off = await replay(cfg, factory, futures, start, minutes, shadow=False)
        on = await replay(cfg, factory, futures, start, minutes, shadow=True)
        same = await replay(cfg, factory, futures, start, minutes, shadow=True, block_off=True)
    finally:
        await engine.dispose()
        await sf.drop_sim_db(base_url)

    keys = lambda ts: [trade_key(t) for t in ts]  # noqa: E731
    check("replay produced live trades", len(off["live"]) > 0, f"{len(off['live'])} trades")
    check(
        "no shadow errors",
        not on["errors"] and not same["errors"],
        str((on["errors"] + same["errors"])[:2]),
    )
    check("live trades identical with shadow on", keys(off["live"]) == keys(on["live"]))
    check(
        "live equity identical with shadow on",
        abs(off["states"][1]["equity"] - on["states"][1]["equity"]) < 1e-9,
    )
    check("shadow started", 2 in on["states"] and 2 in same["states"])
    for name, run in (("filter off", same), ("filter on", on)):
        began = datetime.fromisoformat(run["states"][2]["shadow_meta"]["started_at"])
        live = [t for t in run["live"] if t.entry_at >= began]
        print(
            f"  {name}: since {began:%d %b %H:%M} UTC  live {len(live)} tr "
            f"{sum(t.pnl_usdt for t in live):+.2f}  shadow {len(run['shadow'])} tr "
            f"{sum(t.pnl_usdt for t in run['shadow']):+.2f}"
        )
        if name == "filter off":
            check("filter off: shadow trades equal live trades", keys(live) == keys(run["shadow"]))
            check(
                "filter off: equity equal",
                abs(run["states"][1]["equity"] - run["states"][2]["equity"]) < 1e-9,
            )
    skipped = on["states"].get(2, {}).get("skips", {}).get("SESSION_OPEN", 0)
    check("filter on: setups were blocked", skipped > 0, f"{skipped} skips")
    failed = [r for r in sf.RESULTS if not r[1]]
    print(f"\n{len(sf.RESULTS) - len(failed)}/{len(sf.RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
