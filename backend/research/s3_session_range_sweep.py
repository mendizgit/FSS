"""Strategy 3 backtest: Session Range Sweep (02:00-06:00 NY range, 06:00-10:00 NY sweep + close-through).

Spec: agent-kit/reference/STRATEGY_SESSION_RANGE_SWEEP.md (v1.1). ANALYSIS ONLY.

  uv run python research/s3_session_range_sweep.py --db-host <tss-db-1 ip>

Two exec-resolution runs (the spec wants 1m; the 1m archive covers only 33 days):
  A: exec 5m, 2026-08-02 .. 2026-11-05 (about 95 days, 189 symbols)   <- larger sample
  B: exec 1m, 2026-10-23 .. 2026-11-25 (33 days, 88 symbols)           <- spec resolution
R and N are built from 1h bars with zoneinfo (DST aware). Limit entry (maker fee, fill at the
level or at the open when it gaps through), first retest only, a fill bar that reaches the SL is
an SL loss, TP is not counted on the fill bar (intrabar order unknown), SL before TP elsewhere,
stop exits taker + 1 tick slippage, TP1 limit maker, BE at +1R (from the next bar), 24h max hold.
Beginner mode (100 % at TP1), min_rr 1.0 after fees, min range 0.30 %.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import multiprocessing as mp
import sys
from bisect import bisect_left
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import common as C
from tss.indicators import primitives as P

NY = ZoneInfo("America/New_York")
DATA: dict = {}
SLIP = 1
SL_BUF_ATR = 0.10
MIN_RANGE = 0.003
MIN_RR = 1.0
MAX_HOLD = 24 * 3600


def ny_epoch(d: date, hh: int) -> int:
    return int(datetime(d.year, d.month, d.day, hh, 0, tzinfo=NY).astimezone(UTC).timestamp())


def exec_trade(
    sym,
    ex: C.Bars,
    step: int,
    side: int,
    t_arm: int,
    t_expire: int,
    entry: float,
    sl: float,
    tp1: float,
    tp2: float,
    tick: float,
    taker: float,
    tag: dict,
):
    """Resolve one armed limit order on exec bars. Returns Cand, or None (not filled / no exit)."""
    n = len(ex)
    k = bisect_left(ex.t, t_arm)
    filled = -1
    fill_px = entry
    while k < n and ex.t[k] < t_expire:
        o, h, lo = ex.o[k], ex.h[k], ex.l[k]
        if (side == 1 and o <= sl) or (side == -1 and o >= sl):
            return None  # GAPPED
        if (side == 1 and h >= tp2) or (side == -1 and lo <= tp2):
            if not ((side == 1 and lo <= entry) or (side == -1 and h >= entry)):
                return None  # RAN_AWAY (never retested before the measured move)
        if (side == 1 and lo <= entry) or (side == -1 and h >= entry):
            filled = k
            fill_px = min(entry, o) if side == 1 else max(entry, o)
            break
        k += 1
    if filled < 0:
        return None
    risk0 = abs(fill_px - sl)
    if risk0 <= 0:
        return None
    t_in = ex.t[filled]
    cur_sl = sl
    be = 2 * taker * fill_px + tick
    for k in range(filled, n):
        o, h, lo = ex.o[k], ex.h[k], ex.l[k]
        if k > filled and ex.t[k] - t_in >= MAX_HOLD:
            px = o - side * SLIP * tick
            return C.Cand(
                sym,
                side,
                t_in,
                ex.t[k],
                fill_px,
                sl,
                [(1.0, px, "taker")],
                "maker",
                "TIME",
                tag=tag,
            )
        hit_sl = lo <= cur_sl if side == 1 else h >= cur_sl
        if hit_sl:
            px = (min(cur_sl, o) if side == 1 else max(cur_sl, o)) - side * SLIP * tick
            reason = "BE" if cur_sl != sl else "SL"
            return C.Cand(
                sym,
                side,
                t_in,
                ex.t[k] + step,
                fill_px,
                sl,
                [(1.0, px, "taker")],
                "maker",
                reason,
                tag=tag,
            )
        if k == filled:
            continue
        if (side == 1 and h >= tp1) or (side == -1 and lo <= tp1):
            return C.Cand(
                sym,
                side,
                t_in,
                ex.t[k] + step,
                fill_px,
                sl,
                [(1.0, tp1, "maker")],
                "maker",
                "TP1",
                tag=tag,
            )
        if cur_sl == sl and (
            (side == 1 and h >= fill_px + risk0) or (side == -1 and lo <= fill_px - risk0)
        ):
            cur_sl = fill_px + side * be
    return None


def run_symbol(sym: str):
    b1h = DATA["b1h"][sym]
    ex = DATA["exec"].get(sym)
    sp = DATA["specs"][sym]
    if ex is None or len(ex) < 500 or len(b1h) < 100:
        return sym, {}
    step = DATA["step"]
    t_lo, t_hi = ex.t[0], ex.t[-1]
    idx = {t: i for i, t in enumerate(b1h.t)}
    atr = P.atr(b1h.h, b1h.l, b1h.c, 14)
    pool_g, pool_r = DATA["pool_gate"], DATA["pool_rank"]
    tick, taker = sp.tick, sp.taker
    out: dict = {}
    day = datetime.fromtimestamp(t_lo, UTC).date() - timedelta(days=1)
    last = datetime.fromtimestamp(t_hi, UTC).date()
    while day <= last:
        d = day
        day += timedelta(days=1)
        ts0, ts1, ts2 = ny_epoch(d, 2), ny_epoch(d, 6), ny_epoch(d, 10)
        if ts0 < t_lo or ts2 + MAX_HOLD > t_hi + step:
            continue
        r_idx = [idx.get(t) for t in range(ts0, ts1, 3600)]
        n_idx = [idx.get(t) for t in range(ts1, ts2, 3600)]
        if any(i is None for i in r_idx + n_idx) or len(r_idx) != len(n_idx):
            continue
        hr = max(b1h.h[i] for i in r_idx)
        lr = min(b1h.l[i] for i in r_idx)
        hn = max(b1h.h[i] for i in n_idx)
        ln = min(b1h.l[i] for i in n_idx)
        cn = b1h.c[n_idx[-1]]
        rng = hr - lr
        if rng <= 0 or rng < MIN_RANGE * cn:
            continue
        a = atr[n_idx[-1]]
        if a != a:
            continue
        side = 0
        if ln <= lr - tick and cn > hr:
            side = 1
        elif hn >= hr + tick and cn < lr:
            side = -1
        if side == 0:
            continue
        # pool membership at any 15m step during R or N
        in_g = any(k in pool_g.get(sym, ()) for k in range(ts0, ts2, 900))
        in_r = any(k in pool_r.get(sym, ()) for k in range(ts0, ts2, 900))
        t_arm = ts2
        t_exp = ny_epoch(d, 0) + 24 * 3600 - 60  # 23:59 NY of the setup day
        tp1 = (hn - tick) if side == 1 else (ln + tick)
        tp2 = (hr + 1.0 * rng - tick) if side == 1 else (lr - 1.0 * rng + tick)
        for lvl in (0.5, 0.618, 0.75):
            entry = (lr + lvl * rng) if side == 1 else (hr - lvl * rng)
            entry = C.round_tick(entry, tick)
            for slref in ("sweep", "range"):
                if slref == "sweep":
                    sl = (
                        (ln - (SL_BUF_ATR * a + tick))
                        if side == 1
                        else (hn + (SL_BUF_ATR * a + tick))
                    )
                else:
                    sl = (
                        (lr - (SL_BUF_ATR * a + tick))
                        if side == 1
                        else (hr + (SL_BUF_ATR * a + tick))
                    )
                if (entry - sl) * side <= 0 or (tp1 - entry) * side <= 0:
                    continue
                fees = entry * sp.maker + tp1 * sp.maker
                rr = ((tp1 - entry) * side - fees) / (
                    (entry - sl) * side + entry * sp.maker + sl * taker
                )
                if rr < MIN_RR:
                    continue
                tag = {
                    "lvl": lvl,
                    "slref": slref,
                    "gate": in_g,
                    "rank": in_r,
                    "side": side,
                    "wd": d.weekday(),
                    "fee_free": sp.maker == 0 and sp.taker == 0,
                    "rr": rr,
                }
                c = exec_trade(
                    sym,
                    DATA["exec"][sym],
                    step,
                    side,
                    t_arm,
                    t_exp,
                    entry,
                    sl,
                    tp1,
                    tp2,
                    tick,
                    taker,
                    tag,
                )
                out.setdefault((lvl, slref), []).append((c, tag))
    return sym, out


async def build(args, label, exec_iv):
    b1h = await C.load_interval(args.db_host, "1h")
    b15 = await C.load_interval(args.db_host, "15m")
    exec_b = await C.load_interval(args.db_host, exec_iv)
    specs, denied = await C.load_universe()
    names = C.eligible(exec_b.keys(), specs, denied)
    pool_gate = C.build_pool(b15, 50, gates=True)
    pool_rank = C.build_pool(b15, 50, gates=False)
    DATA.update(
        b1h=b1h,
        exec={n: exec_b[n] for n in names},
        specs=specs,
        pool_gate=pool_gate,
        pool_rank=pool_rank,
        step=60 if exec_iv == "1m" else 300,
    )
    with mp.get_context("fork").Pool(4) as p:
        res = p.map(run_symbol, names, chunksize=4)
    t0 = min(exec_b[n].t[0] for n in names)
    t1 = max(exec_b[n].t[-1] for n in names)
    return res, names, specs, t0, t1


def section(label, res, names, specs, t0, t1):
    ts = C.split_time(t0, t1)
    setups: dict = {}
    for _, d in res:
        for k, lst in d.items():
            setups.setdefault(k, []).extend(lst)

    def pick(key, pool):
        cs = []
        n_setups = 0
        for c, tag in setups.get(key, []):
            if pool == "gate" and not tag["gate"]:
                continue
            if pool == "rank" and not tag["rank"]:
                continue
            n_setups += 1
            if c is not None:
                cs.append(c)
                c.tag = tag
        return cs, n_setups

    rows, fill_rows = [], []
    base_key = (0.5, "sweep")
    base, nset = pick(base_key, "gate")
    tr_base, sk = C.portfolio(base, specs, risk_pct=0.01, daily_loss_pct=0.03)
    for pool in ("gate", "rank", "none"):
        for key in sorted(setups):
            cs, ns = pick(key, pool)
            tr, _ = C.portfolio(cs, specs, risk_pct=0.01, daily_loss_pct=0.03)
            lab = f"entry {key[0]} · SL {key[1]} · pool {pool}"
            rows.append(C.stat_row(lab, tr))
            u = C.unit_stats(cs, specs)
            fill_rows.append(
                [
                    lab,
                    ns,
                    len(cs),
                    f"{(len(cs) / ns * 100) if ns else 0:.0f}%",
                    f"{u['win'] * 100:.0f}%",
                    C.fmt_pf(u["pf"]),
                    f"{u['avg_r']:+.3f}",
                    f"{u['sum_r']:+.1f}",
                ]
            )
    ibs = [x for x in tr_base if x.cand.t_entry < ts]
    oos = [x for x in tr_base if x.cand.t_entry >= ts]
    sides = {s_: [c for c in base if c.tag["side"] == s_] for s_ in (1, -1)}
    wd = {}
    for c in base:
        wd.setdefault(c.tag["wd"], []).append(c)
    ff = {
        True: [c for c in base if c.tag["fee_free"]],
        False: [c for c in base if not c.tag["fee_free"]],
    }

    def us(lst):
        u = C.unit_stats(lst, specs)
        return [
            u["n"],
            f"{u['win'] * 100:.0f}%",
            C.fmt_pf(u["pf"]),
            f"{u['avg_r']:+.3f}",
            f"{u['sum_r']:+.1f}",
        ]

    mix: dict = {}
    for x in tr_base:
        mix.setdefault(x.cand.exit_reason, []).append(x.pnl)
    lines = [
        f"## {label}",
        "",
        f"Period {C.utc(t0)} to {C.utc(t1)} UTC, {len(names)} symbols, IS = first 70 % (to {C.utc(ts)}). "
        f"Account: 300 USDT, risk 1 %, loss cap 3 %, one position, 1 tick stop slippage. Baseline = entry 0.5, SL beyond "
        f"sweep wick, gate pool ({nset} setups passed the filters; skips {sk}).",
        "",
        "### Account simulation, all variants",
        "",
        C.md_table(C.STAT_HEADERS, rows),
        "",
        "### Setups, fill rate and per-trade R (no account limits)",
        "",
        C.md_table(
            ["Config", "Setups", "Filled", "Fill rate", "Win", "PF", "Avg R", "Sum R"], fill_rows
        ),
        "",
        "### Baseline detail",
        "",
        C.md_table(
            C.STAT_HEADERS,
            [
                C.stat_row("baseline full", tr_base),
                C.stat_row("baseline in-sample", ibs),
                C.stat_row("baseline out-of-sample", oos),
            ],
        ),
        "",
        C.md_table(
            ["Group (per-trade R)", "Trades", "Win", "PF", "Avg R", "Sum R"],
            [["longs"] + us(sides[1]), ["shorts"] + us(sides[-1])]
            + [[f"weekday {k}"] + us(v) for k, v in sorted(wd.items())]
            + [["fee-free symbols"] + us(ff[True]), ["fee-paying symbols"] + us(ff[False])],
        ),
        "",
        C.md_table(
            ["Exit", "Trades", "Net USDT"],
            [[k, len(v), f"{sum(v):+.2f}"] for k, v in sorted(mix.items())],
        ),
        "",
        f"Monte Carlo (baseline R, 1000 reshuffles): {C.monte_carlo([x.r for x in tr_base])}",
        "",
    ]
    return lines


async def amain(args) -> None:
    out = ["# Strategy 3: Session Range Sweep (spec STRATEGY_SESSION_RANGE_SWEEP.md v1.1)", ""]
    for label, iv in (
        ("Run A: exec 5m, Aug 2 - Nov 5 (larger sample)", "5m"),
        ("Run B: exec 1m, Oct 23 - Nov 25 (spec resolution)", "1m"),
    ):
        print(label, file=sys.stderr)
        res, names, specs, t0, t1 = await build(args, label, iv)
        out += section(label, res, names, specs, t0, t1)
    out += ["## Verdict", "", "(pending)", ""]
    p = C.write_result("s3_session_range_sweep", "\n".join(out))
    print(p)
    print("\n".join(out[:80]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    asyncio.run(amain(ap.parse_args()))
