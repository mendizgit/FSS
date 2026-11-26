"""S9: 3-unit-only entry rule vs current rules and the session-open filter (shadow method).
Same periods, engine and pinned contract specs as S7/S8. Offline, read-only.

Run: uv run python research/s9_macd_units3.py --db-host <tss-db-1 ip> --specs <pkl> --tag <name>
"""

from __future__ import annotations

import argparse
import asyncio
import math
import multiprocessing as mp
import pickle
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import common as C
from s7_shadow_and_repeat_replay import HEADERS, row
from sqlalchemy import select

from tss.agents.macd_books import fresh_copy
from tss.archive import store
from tss.core.settings import load_config_or_exit
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import WARMUP_BARS, Arm, Contract, Engine, Sym, build_sym

LIVE_START = int(datetime(2026, 11, 22, 23, 30, tzinfo=UTC).timestamp()) // 60
SYMS: list[Sym] = []
PRM: m.Params
PERIOD: dict[str, tuple[int, int]] = {}
# name -> (session filter minutes, minimum units)
VARIANTS: dict[str, tuple[int, int]] = {
    "Current rules": (0, 1),
    "Shadow: session-open filter 60m": (60, 1),
    "3 units only": (0, 3),
    "3 units only + session filter (extra)": (60, 3),
}


class UnitsEngine(Engine):
    """Arms only setups with at least `min_units`; a re-anchor below that cancels the order."""

    def __init__(self, syms: list[Sym], prm: m.Params, min_units: int):
        super().__init__(syms, prm, True)
        self.min_units = min_units

    def try_arm(self, sy: Sym, st: m.Setup, i: int, T: int, k15: int | None) -> Arm | str:
        if st.units < self.min_units:
            return "UNITS"
        return super().try_arm(sy, st, i, T, k15)


def run_one(job: tuple[str, str]) -> tuple[tuple[str, str], list[dict[str, Any]]]:
    period, name = job
    block, min_units = VARIANTS[name]
    syms = [fresh_copy(s) for s in SYMS]
    eng = UnitsEngine(syms, replace(PRM, session_block_min=block), min_units)
    eng.run(*PERIOD[period])
    return job, eng.trades


def unit_rows(trades: list[dict[str, Any]]) -> list[list[Any]]:
    out = []
    for u in (1, 2, 3):
        t = [x for x in trades if x["units"] == u]
        gain = math.fsum(x["net"] for x in t if x["net"] > 0)
        loss = -math.fsum(x["net"] for x in t if x["net"] < 0)
        r = [x["r"] for x in t]
        out.append(
            [
                u,
                len(t),
                f"{math.fsum(x['net'] for x in t):+.2f}",
                f"{gain / loss:.2f}" if loss else "-",
                f"{math.fsum(r) / len(r):+.2f}" if r else "-",
                f"{math.fsum(r) - max(r):+.1f}" if r else "-",
            ]
        )
    return out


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

    text = [f"# S9: 3-unit-only rule ({args.tag} fee snapshot)", ""]
    text.append(
        f"{len(SYMS)} symbols, live engine + today's paper parameters, each period starts flat at "
        "300 USDT. 'Removed' = current-rules trades missing from the variant; 'Added' = new ones."
    )
    for period, (a, b) in PERIOD.items():
        text += ["", f"## {period}: {stamp(a)} to {stamp(b)}", ""]
        base = out[(period, "Current rules")]
        heads = [*HEADERS, "Total R", "Total R w/o best"]
        table = []
        for v in VARIANTS:
            r = [t["r"] for t in out[(period, v)]]
            extra = [f"{math.fsum(r):+.1f}", f"{math.fsum(r) - max(r):+.1f}" if r else "-"]
            table.append(row(v, out[(period, v)], base) + extra)
        text.append(C.md_table(heads, table))
        text += ["", "Current-rules trades by units:", ""]
        cols = ["Units", "Trades", "Net", "PF", "Avg R", "Total R w/o best"]
        text.append(C.md_table(cols, unit_rows(base)))
    path = C.write_result(f"s9_macd_units3_{args.tag}", "\n".join(text) + "\n")
    print(path.read_text())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--until", default="2026-11-26T13:00:00+00:00", help="ignore later bars")
    ap.add_argument("--specs", help="pickle file to pin the contract specs between runs")
    asyncio.run(amain(ap.parse_args()))
