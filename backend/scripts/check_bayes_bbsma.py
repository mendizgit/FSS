# ruff: noqa: E501
"""Numeric check of the pasted 'Bayesian BBSMA' formulas on archived bars (read-only, analysis).

Evaluates the Pine formulas literally (operator precedence kept; x/0 -> NaN like Pine, nz() wraps
the whole expression) and compares them with the closed forms predicted from reading the code.

  uv run python scripts/check_bayes_bbsma.py --db-host <tss-db-1 ip> [--interval 15m] [--symbols 10]
"""

from __future__ import annotations

import argparse
import asyncio
import math
import sys

from sqlalchemy import distinct, select

from tss.archive import store
from tss.core.settings import load_config_or_exit
from tss.indicators import primitives as pr

NAN = math.nan


def div(a: float, b: float) -> float:
    return NAN if b == 0 or a != a or b != b else a / b


def nz(x: float) -> float:
    return 0.0 if x != x else x


def pine_eval(close: list[float], period: int = 20, mult: float = 2.5, lower: float = 15.0):  # type: ignore[no-untyped-def]
    n = len(close)
    basis = pr.sma(close, period)
    sd = pr.stdev(close, period)
    upper = [b + mult * s for b, s in zip(basis, sd, strict=True)]
    sma_v = pr.sma(close, period)  # identical series to `basis`

    def frac(flags: list[float]) -> list[float]:
        return [
            NAN if i < period - 1 else math.fsum(flags[i - period + 1 : i + 1]) / period
            for i in range(n)
        ]

    def flag(f) -> list[float]:  # type: ignore[no-untyped-def]
        return [NAN if basis[i] != basis[i] else (1.0 if f(i) else 0.0) for i in range(n)]

    up_u = frac(flag(lambda i: close[i] > upper[i]))
    dn_u = frac(flag(lambda i: close[i] < upper[i]))
    up_b = frac(flag(lambda i: close[i] > basis[i]))
    dn_b = frac(flag(lambda i: close[i] < basis[i]))
    up_s = frac(flag(lambda i: close[i] > sma_v[i]))
    dn_s = frac(flag(lambda i: close[i] < sma_v[i]))

    down, up, prime = [NAN] * n, [NAN] * n, [NAN] * n
    for i in range(n):
        if up_u[i] != up_u[i]:
            continue
        a, b, c = (
            div(up_u[i], up_u[i] + dn_u[i]),
            div(up_b[i], up_b[i] + dn_b[i]),
            div(up_s[i], up_s[i] + dn_s[i]),
        )
        # Pine: a*b*c / a * b * c + ((1-a)*(1-b)*(1-c))  ==  (((a*b*c)/a)*b)*c + ...
        down[i] = nz(div(a * b * c, a) * b * c + (1 - a) * (1 - b) * (1 - c))
        a2, b2, c2 = (
            div(dn_u[i], dn_u[i] + up_u[i]),
            div(dn_b[i], dn_b[i] + up_b[i]),
            div(dn_s[i], dn_s[i] + up_s[i]),
        )
        up[i] = nz(div(a2 * b2 * c2, a2) * b2 * c2 + (1 - a2) * (1 - b2) * (1 - c2))
    for i in range(n):
        if down[i] != down[i]:
            continue
        p, q = down[i], up[i]
        prime[i] = nz(div(p * q, p) * q + (1 - p) * (1 - q))
    return upper, up_u, up_b, down, up, prime, lower / 100


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--interval", default="15m")
    ap.add_argument("--symbols", type=int, default=10)
    args = ap.parse_args()
    cfg = load_config_or_exit()
    engine = store.create_archive_engine(
        cfg.settings, cfg.thresholds.archive.database, args.db_host
    )
    factory = store.create_archive_session_factory(engine)
    k = store.KlineArchive
    async with factory() as session:
        names = sorted(
            (
                await session.execute(select(distinct(k.symbol)).where(k.interval == args.interval))
            ).scalars()
        )[: args.symbols]
    tot = dict(bars=0, down0=0, prime0=0, up_pred_ok=0, up_pred_n=0, long_pp=0, long_su=0)
    short_pp = short_sd = 0
    lag20_ok = lag20_n = 0
    first_break_ok = first_break_n = 0
    for name in names:
        async with factory() as session:
            rows = (
                await session.execute(
                    select(k.close)
                    .where(k.symbol == name, k.interval == args.interval)
                    .order_by(k.open_time)
                )
            ).all()
        close = [float(r[0]) for r in rows]
        upper, up_u, up_b, down, up, prime, thr = pine_eval(close)
        n = len(close)
        for i in range(40, n):
            if down[i] != down[i]:
                continue
            tot["bars"] += 1
            tot["down0"] += down[i] == 0.0
            tot["prime0"] += prime[i] == 0.0
            # prediction: with no close above the upper band in 20 bars, up == d^4 (d = share below SMA)
            if up_u[i] == 0.0:
                d = 1 - up_b[i]
                tot["up_pred_n"] += 1
                tot["up_pred_ok"] += abs(up[i] - d**4) < 1e-9
            lp = prime[i] > thr and prime[i - 1] == 0
            ls = up[i] < 1 and up[i - 1] == 1
            sp = prime[i] == 0 and prime[i - 1] > thr
            ss = down[i] < 1 and down[i - 1] == 1
            tot["long_pp"] += lp
            tot["long_su"] += ls
            short_pp += sp
            short_sd += ss
            if lp:  # predicted: first close above the upper band within 20 bars
                first_break_n += 1
                first_break_ok += close[i] > upper[i] and not any(
                    close[j] > upper[j] for j in range(i - 20, i) if upper[j] == upper[j]
                )
            if sp:  # predicted: the breakout bar left the 20-bar window exactly 20 bars ago
                lag20_n += 1
                lag20_ok += close[i - 20] > upper[i - 20]
    print(f"symbols={len(names)} interval={args.interval} bars_evaluated={tot['bars']}")
    pct = lambda a, b: f"{a / b:.1%}" if b else "n/a"  # noqa: E731
    print(f"sigmaProbsDown == 0     : {pct(tot['down0'], tot['bars'])} of bars")
    print(f"probPrime == 0          : {pct(tot['prime0'], tot['bars'])} of bars")
    print(
        f"sigmaProbsUp == d^4 when no close above upper band in 20 bars: "
        f"{tot['up_pred_ok']}/{tot['up_pred_n']}"
    )
    print(
        f"signals: long via probPrime {tot['long_pp']} | long via sigmaUp {tot['long_su']} | "
        f"short via probPrime {short_pp} | short via sigmaDown {short_sd}"
    )
    print(
        f"long-probPrime bar = first close above 2.5-sigma upper band in 20 bars: {first_break_ok}/{first_break_n}"
    )
    print(
        f"short-probPrime bar = breakout bar left the window exactly 20 bars ago: {lag20_ok}/{lag20_n}"
    )
    await engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
