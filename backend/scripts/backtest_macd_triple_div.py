"""Offline backtest: MACD triple divergence.

Spec: agent-kit/reference/STRATEGY_MACD_TRIPLE_DIVERGENCE.md
ANALYSIS ONLY: reads the archive (1m / 15m / 1h) and one public MEXC contract-detail call.
No orders, no private endpoints.

  uv run python scripts/backtest_macd_triple_div.py --db-host <tss-db-1 ip>
  options: --symbols N  --no-level  --no-pool  --runner  --slip-ticks N  --fee-mult X  --csv path

Replay rules: closed bars only; higher timeframes read only from bars closed before the 1m bar
closes; stop entry fills at the level (at the open when the bar gaps through it) plus slippage;
SL is checked before TP in the same bar (also on the fill bar); BE/stop moves apply from the next
bar; fees from today's contract detail (taker on entry and SL, maker on TP).
Order flow (spec §9) is NOT backtestable on MEXC history and is not evaluated here.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import distinct, select

from tss.archive import store
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import HOST, MexcFuturesClient
from tss.core.settings import load_config_or_exit
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import WARMUP_BARS, Contract, Engine, Sym, build_sym

# ---------------------------------------------------------------- data loading


async def fetch_contracts(http: HttpClient) -> dict[str, Contract]:
    specs = await MexcFuturesClient(http).contract_specs()
    return {
        k: Contract(v.tick, v.size, v.vol_unit, v.min_vol, m.Fees(maker=v.maker, taker=v.taker))
        for k, v in specs.items()
    }


async def load_cols(factory: Any, symbol: str, interval: str) -> list[tuple[Any, ...]]:
    k = store.KlineArchive
    stmt = (
        select(k.open_time, k.open, k.high, k.low, k.close, k.volume, k.amount)
        .where(k.symbol == symbol, k.interval == interval)
        .order_by(k.open_time)
    )
    async with factory() as session:
        return [tuple(r) for r in (await session.execute(stmt)).all()]


# ---------------------------------------------------------------- report


def stats(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "trades=0"
    wins = [r["net"] for r in rows if r["net"] > 0]
    losses = [-r["net"] for r in rows if r["net"] < 0]
    pf = (sum(wins) / sum(losses)) if losses else math.inf
    net = sum(r["net"] for r in rows)
    avg_r = statistics.fmean(r["r"] for r in rows)
    return (
        f"trades={len(rows):<4} win={len(wins) / len(rows):5.1%} net={net:8.2f} "
        f"PF={pf:5.2f} avgR={avg_r:6.2f} fees={sum(r['fees'] for r in rows):6.2f}"
    )


def max_dd(rows: list[dict[str, Any]], start: float) -> float:
    eq, peak, dd = start, start, 0.0
    for r in sorted(rows, key=lambda x: x["exit_t"]):
        eq += r["net"]
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return dd


def report(eng: Engine, prm: m.Params, days: float) -> None:
    rows = eng.trades
    print(f"\n=== MACD triple divergence | {days:.0f} d | start {prm.start_capital:.0f} USDT ===")
    print("ALL      ", stats(rows))
    print(f"end equity {eng.equity:.2f} | max drawdown {max_dd(rows, prm.start_capital):.2f}")
    print(f"halt days: {dict(eng.halt_days)} | setups seen {eng.setups_seen} | arms {eng.arms}")
    print(f"entry skips: {dict(eng.skips)}")
    print(f"arm cancels: {dict(eng.cancels)}")
    for title, key in (
        ("by setup", "kind"),
        ("by units", "units"),
        ("by side", "side"),
        ("by fee-free", "fee_free"),
        ("by exit", "reason"),
    ):
        print(f"-- {title}")
        grp: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            grp[r[key]].append(r)
        for k in sorted(grp, key=str):
            print(f"  {k!s:<12}", stats(grp[k]))
    if rows:
        mid = sorted(r["exit_t"] for r in rows)[len(rows) // 2]
        print("-- halves (by exit time)")
        print("  first   ", stats([r for r in rows if r["exit_t"] < mid]))
        print("  second  ", stats([r for r in rows if r["exit_t"] >= mid]))
        print("-- per symbol (worst / best 5 by net)")
        per: dict[str, float] = defaultdict(float)
        for r in rows:
            per[r["symbol"]] += r["net"]
        ranked = sorted(per.items(), key=lambda kv: kv[1])
        print(
            "  ",
            [(k, round(v, 2)) for k, v in ranked[:5]],
            [(k, round(v, 2)) for k, v in ranked[-5:]],
        )


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--symbols", type=int, default=None)
    ap.add_argument("--no-level", action="store_true")
    ap.add_argument("--no-pool", action="store_true", help="skip the movers-pool gates")
    ap.add_argument("--runner", action="store_true")
    ap.add_argument("--window", default=None, help="UTC trading hours, e.g. 0-21 (else 24h)")
    ap.add_argument("--slip-ticks", type=int, default=1)
    ap.add_argument("--fee-mult", type=float, default=1.0)
    ap.add_argument("--csv", default=None)
    ap.add_argument("--exclude", default="", help="comma list of symbols to leave out")
    args = ap.parse_args()

    prm = replace(
        m.Params(),
        blackouts_utc=m.window_blackouts(*(int(x) for x in args.window.split("-")))
        if args.window
        else m.Params().blackouts_utc,
        require_level=not args.no_level,
        runner_mode=args.runner,
        slippage_ticks=args.slip_ticks,
    )
    cfg = load_config_or_exit()
    engine = store.create_archive_engine(
        cfg.settings, cfg.thresholds.archive.database, args.db_host
    )
    factory = store.create_archive_session_factory(engine)
    http = HttpClient({HOST: cfg.thresholds.mexc.max_requests_per_second})
    try:
        contracts = await fetch_contracts(http)
    finally:
        await http.aclose()
    async with factory() as session:
        names = sorted(
            (
                await session.execute(
                    select(distinct(store.KlineArchive.symbol)).where(
                        store.KlineArchive.interval == "1m"
                    )
                )
            ).scalars()
        )
    skip_names = {x for x in args.exclude.split(",") if x}
    names = [n for n in names if n not in skip_names and not cfg.denylist.is_denied(n)]
    if args.symbols:
        names = names[: args.symbols]
    syms: list[Sym] = []
    for name in names:
        ct = contracts.get(name)
        if ct is None:
            print(f"skip {name}: contract detail missing a required field")
            continue
        if args.fee_mult != 1.0:
            ct = replace(
                ct, fees=m.Fees(ct.fees.maker * args.fee_mult, ct.fees.taker * args.fee_mult)
            )
        r1 = await load_cols(factory, name, "1m")
        r15 = await load_cols(factory, name, "15m")
        r60 = await load_cols(factory, name, "1h")
        if len(r1) < WARMUP_BARS + 100 or len(r15) < 200 or len(r60) < 300:
            print(
                f"skip {name}: not enough archived bars (1m={len(r1)} 15m={len(r15)} 1h={len(r60)})"
            )
            continue
        syms.append(build_sym(name, ct, r1, r15, r60, prm, gates=not args.no_pool))
    await engine.dispose()
    if not syms:
        print("no symbols to test")
        return 1
    first = min(sy.mins[0] for sy in syms) + WARMUP_BARS
    last = max(sy.mins[-1] for sy in syms) + 1
    gaps = sum((sy.mins[-1] - sy.mins[0] + 1) - len(sy.mins) for sy in syms)
    print(
        f"symbols={len(syms)} window={datetime.fromtimestamp(first * 60, UTC):%Y-%m-%d %H:%M} -> "
        f"{datetime.fromtimestamp(last * 60, UTC):%Y-%m-%d %H:%M} UTC | 1m gaps total {gaps} "
        f"| pool gates {'off' if args.no_pool else 'on'} "
        f"| levels {'off' if args.no_level else 'on'}"
        f" | runner {args.runner} | slip {args.slip_ticks} tick | fee x{args.fee_mult}"
    )
    eng = Engine(syms, prm, use_pool=not args.no_pool)
    eng.run(first, last)
    report(eng, prm, (last - first) / 1440)
    if args.csv and eng.trades:
        with open(args.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(eng.trades[0]))
            w.writeheader()
            w.writerows(eng.trades)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(main()))
