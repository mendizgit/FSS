"""S7: replay of (a) the session-open filter and (b) same-symbol cooldowns after a losing or
breakeven exit, with the live engine and today's paper parameters. Offline, read-only.

Two periods, each starting flat at 300 USDT: PRE = 1m archive before live paper trading started
(independent of the live trades), LIVE = since 2026-11-22 23:30 UTC.

Run: uv run python research/s7_shadow_and_repeat_replay.py --db-host <tss-db-1 ip>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import multiprocessing as mp
import pickle
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import common as C
from sqlalchemy import select

from tss.agents.macd_books import fresh_copy
from tss.archive import store
from tss.core.settings import load_config_or_exit
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import WARMUP_BARS, Arm, Contract, Engine, Pos, Sym, build_sym
from tss.domain.paper_compare import copy_stats

LIVE_START = int(datetime(2026, 11, 22, 23, 30, tzinfo=UTC).timestamp()) // 60
SYMS: list[Sym] = []
PRM: m.Params
PERIOD: dict[str, tuple[int, int]] = {}
# name -> (session filter minutes, cooldown minutes, exit reasons that start the cooldown)
VARIANTS: dict[str, tuple[int, int, tuple[str, ...]]] = {
    "Current rules": (0, 0, ()),
    "Session-open filter 60m": (60, 0, ()),
    "Wait 5m after SL (same coin)": (0, 5, ("SL",)),
    "Wait 5m after SL or BE": (0, 5, ("SL", "BE")),
    "Wait 15m after SL": (0, 15, ("SL",)),
    "Wait 15m after SL or BE": (0, 15, ("SL", "BE")),
    "Wait 30m after SL or BE": (0, 30, ("SL", "BE")),
}


class WaitEngine(Engine):
    """Cancels a stop entry that would FILL within `wait` minutes of that symbol's exit."""

    def __init__(self, syms: list[Sym], prm: m.Params, wait: int, reasons: tuple[str, ...]):
        super().__init__(syms, prm, True)
        self.wait, self.reasons = wait, reasons
        self.blocked_until: dict[str, int] = {}

    def close_all(
        self, sy: Sym, pos: Pos, price: float, limit: bool, reason: str, t_m: int
    ) -> None:
        super().close_all(sy, pos, price, limit, reason, t_m)
        if reason in self.reasons:
            self.blocked_until[sy.name] = t_m + self.wait

    def process_arm(self, sy: Sym, arm: Arm, i: int, m_: int) -> None:
        d, entry = arm.setup.d, arm.plan.entry
        touched = (sy.s.high[i] >= entry) if d > 0 else (sy.s.low[i] <= entry)
        if touched and m_ <= self.blocked_until.get(sy.name, -1):
            return self.cancel(sy, "WAIT")
        return super().process_arm(sy, arm, i, m_)


def run_one(job: tuple[str, str]) -> tuple[tuple[str, str], list[dict[str, Any]]]:
    period, name = job
    block, wait, reasons = VARIANTS[name]
    syms = [fresh_copy(s) for s in SYMS]
    eng = WaitEngine(syms, replace(PRM, session_block_min=block), wait, reasons)
    eng.run(*PERIOD[period])
    return job, eng.trades


def row(name: str, trades: list[dict[str, Any]], base: list[dict[str, Any]]) -> list[Any]:
    s = copy_stats([(t["net"], t["fees"]) for t in trades])
    key = lambda t: (t["symbol"], t["entry_t"])  # noqa: E731
    mine, theirs = {key(t) for t in trades}, {key(t) for t in base}
    gone = [t for t in base if key(t) not in mine]
    new = [t for t in trades if key(t) not in theirs]
    wins_gone = [t["net"] for t in gone if t["net"] > 0]
    return [
        name,
        s.trades,
        f"{100 * s.wins / s.trades:.0f}%" if s.trades else "-",
        f"{s.net_usdt:+.2f}",
        f"{s.profit_factor:.2f}" if s.profit_factor is not None else "-",
        f"{s.net_without_best_usdt:+.2f}",
        f"{s.max_drawdown_usdt:.1f}",
        len(gone),
        f"{len(wins_gone)} ({math.fsum(wins_gone):+.1f})",
        len(new),
    ]


HEADERS = [
    "Variant",
    "Trades",
    "Win",
    "Net",
    "PF",
    "Net w/o best",
    "Max DD",
    "Removed",
    "Winners removed (USDT)",
    "Added",
]


async def amain(args: argparse.Namespace) -> None:
    global PRM
    cfg = load_config_or_exit()
    c = cfg.thresholds.macd_paper
    PRM = replace(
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
    # contract specs can differ between calls (MEXC fee fields flicker): pin them per file
    cache = Path(args.specs) if args.specs else None
    if cache and cache.exists():
        specs, denied = pickle.loads(cache.read_bytes())
    else:
        specs, denied = await C.load_universe()
        if cache:
            cache.write_bytes(pickle.dumps((specs, denied)))
    until = datetime.fromisoformat(args.until)
    engine = store.create_archive_engine(
        cfg.settings, cfg.thresholds.archive.database, args.db_host
    )
    factory = store.create_archive_session_factory(engine)
    k = store.KlineArchive

    async def rows(sym: str, itv: str) -> list[tuple[Any, ...]]:
        stmt = (
            select(k.open_time, k.open, k.high, k.low, k.close, k.volume, k.amount)
            .where(k.symbol == sym, k.interval == itv, k.open_time < until)
            .order_by(k.open_time)
        )
        async with factory() as s:
            return [tuple(r) for r in (await s.execute(stmt)).all()]

    async with factory() as s:
        names = sorted(
            (await s.execute(select(k.symbol).where(k.interval == "1m").distinct())).scalars()
        )
    for n in names:
        if n not in specs or n in denied:
            continue
        r1, r15, r60 = await rows(n, "1m"), await rows(n, "15m"), await rows(n, "1h")
        if len(r1) < WARMUP_BARS + 100 or len(r15) < 200 or len(r60) < 300:
            continue
        v = specs[n]
        ct = Contract(v.tick, v.size, v.vol_unit, v.min_vol, m.Fees(v.maker, v.taker))
        SYMS.append(build_sym(n, ct, r1, r15, r60, PRM, gates=True))
    await engine.dispose()
    first = min(s.mins[0] for s in SYMS) + WARMUP_BARS
    last = max(s.mins[-1] for s in SYMS) + 1
    PERIOD.update({"PRE": (first, LIVE_START), "LIVE": (LIVE_START, last)})
    print(f"symbols {len(SYMS)}", file=sys.stderr)

    jobs = [(p, v) for p in PERIOD for v in VARIANTS]
    with mp.get_context("fork").Pool(4) as pool:
        out = dict(pool.map(run_one, jobs, chunksize=1))

    def stamp(mm: int) -> str:
        return datetime.fromtimestamp(mm * 60, UTC).strftime("%Y-%m-%d %H:%M UTC")

    text = ["# S7: session-open filter and same-coin wait rules (replay)", ""]
    text.append(
        f"{len(SYMS)} symbols, live engine + today's paper parameters, each period starts flat at "
        "300 USDT. 'Removed' = current-rules trades missing from the variant; 'Added' = new ones."
    )
    for period, (a, b) in PERIOD.items():
        text += ["", f"## {period}: {stamp(a)} to {stamp(b)}", ""]
        base = out[(period, "Current rules")]
        text.append(C.md_table(HEADERS, [row(v, out[(period, v)], base) for v in VARIANTS]))
    if args.dump:
        with open(args.dump, "w", encoding="utf-8") as f:
            json.dump(out[("LIVE", "Current rules")], f)
    path = C.write_result("s7_shadow_and_repeat_replay", "\n".join(text) + "\n")
    print(path.read_text())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--dump", help="write the LIVE current-rules trades to this JSON file")
    ap.add_argument("--until", default="2026-11-26T04:00:00+00:00", help="ignore later bars")
    ap.add_argument("--specs", help="pickle file to pin the contract specs between runs")
    asyncio.run(amain(ap.parse_args()))
