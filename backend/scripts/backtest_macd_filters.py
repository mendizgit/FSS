"""Offline A/B: MACD triple divergence + nQQE / Banker confirmation filters (analysis only).

Filters are pre-declared, evaluated on the last CLOSED 15m bar at arm time, no tuning:
  qqe          long needs QQEF > QQES, short needs QQEF < QQES   (nQQE 14/5, 15m)
  banker       long needs a Banker entry (fund crosses above bullbearline while bullbearline < 25)
               within the last 8 15m bars; short = mirror (cross below while bullbearline > 75)
  banker_zone  long needs bullbearline < 25, short needs bullbearline > 75 (last closed 15m bar)
Everything else is the spec baseline (pool gates + levels on, 1 tick slippage, 24 h).

  uv run python scripts/backtest_macd_filters.py --db-host <tss-db-1 ip> --exclude A,B
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from backtest_macd_triple_div import fetch_contracts, load_cols, max_dd, stats
from tss.archive import store
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import HOST, MexcFuturesClient  # noqa: F401
from tss.core.settings import load_config_or_exit
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import WARMUP_BARS, Arm, Engine, Sym, build_sym
from tss.indicators import primitives as pr
from tss.indicators.qqe_banker import banker, qqe

RECENT = 8


@dataclass
class Factors:
    idx: dict[int, int]  # 15m open minute -> index
    qf: list[float]
    qs: list[float]
    bbl: list[float]
    buy_recent: list[bool]
    sell_recent: list[bool]


def make_factors(rows15: list[tuple[Any, ...]]) -> Factors:
    mins = [int(r[0].timestamp()) // 60 for r in rows15]
    o, h, lo, c = ([float(r[j]) for r in rows15] for j in (1, 2, 3, 4))
    qf, qs = qqe(c)
    fund, bbl = banker(o, h, lo, c)
    n = len(c)
    buy = [False] * n
    sell = [False] * n
    for i in range(1, n):
        if any(pr.isnan(x) for x in (fund[i], fund[i - 1], bbl[i], bbl[i - 1])):
            continue
        buy[i] = fund[i - 1] <= bbl[i - 1] and fund[i] > bbl[i] and bbl[i] < 25
        sell[i] = fund[i - 1] >= bbl[i - 1] and fund[i] < bbl[i] and bbl[i] > 75
    br = [any(buy[max(0, i - RECENT + 1) : i + 1]) for i in range(n)]
    sr = [any(sell[max(0, i - RECENT + 1) : i + 1]) for i in range(n)]
    return Factors({mm: i for i, mm in enumerate(mins)}, qf, qs, bbl, br, sr)


def passes(f: Factors, k: int, long: bool, mode: str) -> bool:
    if mode == "qqe":
        a, b = f.qf[k], f.qs[k]
        return not (pr.isnan(a) or pr.isnan(b)) and ((a > b) if long else (a < b))
    if mode == "banker":
        return f.buy_recent[k] if long else f.sell_recent[k]
    if mode == "banker_zone":
        v = f.bbl[k]
        return not pr.isnan(v) and ((v < 25) if long else (v > 75))
    return True


class FilterEngine(Engine):
    def __init__(
        self, syms: list[Sym], prm: m.Params, use_pool: bool, mode: str, fac: dict[str, Factors]
    ):
        super().__init__(syms, prm, use_pool)
        self.mode, self.fac = mode, fac

    def try_arm(self, sy: Sym, st: m.Setup, i: int, T: int, k15: int | None) -> Arm | str:
        res = super().try_arm(sy, st, i, T, k15)
        if isinstance(res, str) or self.mode == "none":
            return res
        f = self.fac.get(sy.name)
        k = f.idx.get((T // 15) * 15 - 15) if f else None
        if f is None or k is None or not passes(f, k, st.d > 0, self.mode):
            return "FILTER_" + self.mode.upper()
        return res


def tag(
    rows: list[dict[str, Any]], fac: dict[str, Factors], mode: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    keep: list[dict[str, Any]] = []
    rej: list[dict[str, Any]] = []
    for r in rows:
        f = fac.get(r["symbol"])
        em = int(datetime.fromisoformat(r["entry_t"]).timestamp()) // 60
        k = f.idx.get((em // 15) * 15 - 15) if f else None
        ok = f is not None and k is not None and passes(f, k, r["side"] == "LONG", mode)
        (keep if ok else rej).append(r)
    return keep, rej


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--exclude", default="")
    ap.add_argument("--slip-ticks", type=int, default=1)
    ap.add_argument(
        "--cohort-start", default=None, help="ISO time: keep symbols whose first 1m bar is <= it"
    )
    ap.add_argument("--until", default=None, help="ISO time (UTC): drop all bars opened after it")
    args = ap.parse_args()
    prm = m.Params(slippage_ticks=args.slip_ticks)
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
    fac: dict[str, Factors] = {}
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
        fac[name] = make_factors(r15)
    await aeng.dispose()
    print(f"symbols={len(raw)} (excluded {sorted(skip)})")

    def fresh() -> list[Sym]:
        return [build_sym(n, contracts[n], *raw[n], prm, gates=True) for n in raw]

    base_trades: list[dict[str, Any]] = []
    for mode in ("none", "qqe", "banker", "banker_zone"):
        syms = fresh()
        first = min(sy.mins[0] for sy in syms) + WARMUP_BARS
        last = max(sy.mins[-1] for sy in syms) + 1
        eng = FilterEngine(syms, prm, True, mode, fac)
        eng.run(first, last)
        rows = eng.trades
        print(f"\n=== filter: {mode} ({(last - first) / 1440:.0f} d) ===")
        print(
            "ALL    ",
            stats(rows),
            f"| end {eng.equity:.2f} maxDD {max_dd(rows, prm.start_capital):.2f}",
        )
        if rows:
            mid = sorted(r["exit_t"] for r in rows)[len(rows) // 2]
            print("first  ", stats([r for r in rows if r["exit_t"] < mid]))
            print("second ", stats([r for r in rows if r["exit_t"] >= mid]))
            per: dict[str, float] = defaultdict(float)
            for r in rows:
                per[r["symbol"]] += r["net"]
            print("ex-best-symbol net:", round(sum(per.values()) - max(per.values()), 2))
            for side in ("LONG", "SHORT"):
                print(f"{side:<7}", stats([r for r in rows if r["side"] == side]))
        print("skips:", {k: v for k, v in eng.skips.items() if k.startswith("FILTER")})
        if mode == "none":
            base_trades = rows
    print("\n=== baseline trades split by factor state at entry (path-independent view) ===")
    for mode in ("qqe", "banker", "banker_zone"):
        keep, rej = tag(base_trades, fac, mode)
        print(f"-- {mode}")
        print("  pass  ", stats(keep))
        print("  fail  ", stats(rej))
    return 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(main()))
