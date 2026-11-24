"""Offline A/B for MACD paper guards (analysis only): 24h-turnover floor + per-symbol stop cooldown.

Runs the live configuration (window 05:00-00:00 IST, day starts 23:30 UTC, 100 USDT profit target)
for each variant on the same data. Variants are pre-declared (no tuning).

  uv run python scripts/backtest_macd_guards.py --db-host <ip> --exclude A,B [--cohort-start ISO]
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import math
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from backtest_macd_triple_div import fetch_contracts, load_cols, max_dd, stats
from tss.archive import store
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import HOST
from tss.core.settings import load_config_or_exit
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import WARMUP_BARS, Arm, Engine, Sym, build_sym


def pool_flags_floor(r15: list[tuple[Any, ...]], floor: float) -> list[bool]:
    amt = [float(r[6] or 0.0) for r in r15]
    out: list[bool] = []
    for k, r in enumerate(r15):
        o_, c_ = float(r[1]), float(r[4])
        chg = abs(c_ - o_) / o_ * 100 if o_ else 0.0
        ok = False
        if k >= 96:
            med = statistics.median(amt[k - 96 : k])
            ok = (
                chg >= 1.5
                and med > 0
                and amt[k] / med >= 1.5
                and math.fsum(amt[k - 95 : k + 1]) >= floor
            )
        out.append(ok)
    return out


class GuardEngine(Engine):
    def __init__(self, syms: list[Sym], prm: m.Params, max_stops: int | None) -> None:
        super().__init__(syms, prm, True)
        self.max_stops = max_stops
        self.stops: Counter[tuple[str, int]] = Counter()

    def close_all(
        self, sy: Sym, pos: Any, price: float, limit: bool, reason: str, t_m: int
    ) -> None:
        super().close_all(sy, pos, price, limit, reason, t_m)
        if reason == "SL":
            self.stops[(sy.name, self.day)] += 1

    def try_arm(self, sy: Sym, st: m.Setup, i: int, T: int, k15: int | None) -> Arm | str:
        if self.max_stops is not None and self.stops[(sy.name, self.day)] >= self.max_stops:
            return "COOLDOWN"
        return super().try_arm(sy, st, i, T, k15)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--exclude", default="")
    ap.add_argument("--cohort-start", default=None)
    ap.add_argument("--until", default=None)
    args = ap.parse_args()
    a, b = 23 * 60 + 30, 18 * 60 + 30
    prm = replace(
        m.Params(),
        blackouts_utc=m.window_blackouts_min(a, b),
        daily_profit_usdt=100.0,
        day_offset_min=a,
    )
    cfg = load_config_or_exit()
    aeng = store.create_archive_engine(cfg.settings, cfg.thresholds.archive.database, args.db_host)
    factory = store.create_archive_session_factory(aeng)
    http = HttpClient({HOST: cfg.thresholds.mexc.max_requests_per_second})
    try:
        contracts = await fetch_contracts(http)
    finally:
        await http.aclose()
    async with factory() as session:
        names = sorted(
            (
                await session.execute(
                    select(store.KlineArchive.symbol)
                    .where(store.KlineArchive.interval == "1m")
                    .distinct()
                )
            ).scalars()
        )
    skip = {x for x in args.exclude.split(",") if x}
    names = [n for n in names if n not in skip and not cfg.denylist.is_denied(n)]
    raw: dict[str, tuple[list[Any], list[Any], list[Any]]] = {}
    for name in names:
        if name not in contracts:
            continue
        r1 = await load_cols(factory, name, "1m")
        r15 = await load_cols(factory, name, "15m")
        r60 = await load_cols(factory, name, "1h")
        if len(r1) < WARMUP_BARS + 100 or len(r15) < 200 or len(r60) < 300:
            continue
        if args.cohort_start and r1[0][0] > datetime.fromisoformat(args.cohort_start).replace(
            tzinfo=UTC
        ):
            continue
        if args.until:
            u = datetime.fromisoformat(args.until).replace(tzinfo=UTC)
            r1, r15, r60 = ([r for r in rs if r[0] <= u] for rs in (r1, r15, r60))
        raw[name] = (r1, r15, r60)
    await aeng.dispose()
    print(f"symbols={len(raw)} | live window 05:00-00:00 IST, profit target 100, loss cap 3%")

    variants: list[tuple[str, float, int | None]] = [
        ("baseline (1M, no cooldown)", 1e6, None),
        ("floor 3M", 3e6, None),
        ("floor 5M", 5e6, None),
        ("floor 10M", 10e6, None),
        ("cooldown 2 stops/day", 1e6, 2),
        ("cooldown 1 stop/day", 1e6, 1),
        ("floor 5M + cooldown 2", 5e6, 2),
    ]
    for label, floor, ms in variants:
        syms = []
        for n, (r1, r15, r60) in raw.items():
            sy = build_sym(n, contracts[n], r1, r15, r60, prm, gates=True)
            sy.pool_ok = pool_flags_floor(r15, floor)
            syms.append(sy)
        first = min(sy.mins[0] for sy in syms) + WARMUP_BARS
        last = max(sy.mins[-1] for sy in syms) + 1
        eng = GuardEngine(syms, prm, ms)
        eng.run(first, last)
        rows = eng.trades
        print(f"\n--- {label} ---")
        print(stats(rows), f"| end {eng.equity:.2f} maxDD {max_dd(rows, prm.start_capital):.2f}")
        if rows:
            mid = sorted(r["exit_t"] for r in rows)[len(rows) // 2]
            f1 = [r for r in rows if r["exit_t"] < mid]
            f2 = [r for r in rows if r["exit_t"] >= mid]
            print("  first :", stats(f1))
            print("  second:", stats(f2))
            per: dict[str, float] = defaultdict(float)
            for r in rows:
                per[r["symbol"]] += r["net"]
            print(
                f"  ex-best-symbol net {sum(per.values()) - max(per.values()):.2f} | "
                f"halt days {dict(eng.halt_days)} | cooldown skips {eng.skips.get('COOLDOWN', 0)}"
            )
    return 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(main()))
