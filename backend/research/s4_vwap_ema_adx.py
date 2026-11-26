"""Strategy 4 backtest: VWAP / EMA11 / ADX (15m bias, 5m entry) on fee-free symbols.

Spec: agent-kit/reference/STRATEGY_VWAP_EMA_ADX.md (v1). ANALYSIS ONLY. Already tested once on
2026-11-13 (-86.8 USDT, PF 0.80); this re-run uses the same spec on today's archive and adds the
IS/OOS split and slippage variants.

  uv run python research/s4_vwap_ema_adx.py --db-host <tss-db-1 ip>

Universe: contracts whose maker and taker fee are both 0 today (denylist applied). Data: archive
5m + 15m, 2026-08-02 .. 2026-11-05. Rules: 15m bias from the last closed 15m bar; VWAP resets at
00:00 UTC; entry at the next 5m open; SL = 1 ATR14(5m); BE at +0.5R (from the next bar); exit
when a 5m close crosses back through EMA11 (next open); SL before exit in the same bar; first win
stops the UTC day, daily loss cap 4 %, one position at a time, risk 1 %.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import multiprocessing as mp
import sys
from bisect import bisect_right

import common as C
from tss.indicators import primitives as P

DATA: dict = {}


def run_symbol(sym: str):
    b5, b15 = DATA["b5"][sym], DATA["b15"][sym]
    sp = DATA["specs"][sym]
    if len(b5) < 1000 or len(b15) < 300:
        return sym, {}
    t_end = b5.t[-1] + 300
    k15 = bisect_right(b15.t, t_end - 900)
    for a in ("t", "o", "h", "l", "c", "v", "a"):
        setattr(b15, a, getattr(b15, a)[:k15])
    day = lambda t: t // 86400  # noqa: E731
    ema5 = P.ema(b5.c, 11)
    vw5 = C.vwap_session(b5.t, b5.h, b5.l, b5.c, b5.v, day)
    atr5 = P.atr(b5.h, b5.l, b5.c, 14)
    _, _, adx5 = C.adx_dmi(b5.h, b5.l, b5.c, 14)
    ema15 = P.ema(b15.c, 11)
    vw15 = C.vwap_session(b15.t, b15.h, b15.l, b15.c, b15.v, day)
    pdi, mdi, adx15 = C.adx_dmi(b15.h, b15.l, b15.c, 14)
    close15 = [t + 900 for t in b15.t]
    tick = sp.tick
    n = len(b5)
    out: dict = {}
    for adx_on in (True, False):
        # bias per 15m bar
        bias = [0] * len(b15)
        for i in range(len(b15)):
            if ema15[i] != ema15[i] or vw15[i] != vw15[i]:
                continue
            ok = (adx15[i] >= 20) if adx_on and adx15[i] == adx15[i] else (not adx_on)
            if not ok:
                continue
            if ema15[i] > vw15[i] and (pdi[i] > mdi[i] or not adx_on):
                bias[i] = 1
            elif ema15[i] < vw15[i] and (mdi[i] > pdi[i] or not adx_on):
                bias[i] = -1
        sigs = []  # (j signal bar, side)
        armed = 0
        arm_bar = -1
        free_until = -1
        for j in range(60, n - 1):
            if ema5[j] != ema5[j] or vw5[j] != vw5[j] or ema5[j - 1] != ema5[j - 1]:
                continue
            up = ema5[j] > vw5[j]
            dn = ema5[j] < vw5[j]
            if up and not (ema5[j - 1] > vw5[j - 1]):
                armed, arm_bar = 1, j
            elif dn and not (ema5[j - 1] < vw5[j - 1]):
                armed, arm_bar = -1, j
            elif (armed == 1 and not up) or (armed == -1 and not dn):
                armed = 0
            if armed == 0 or j < free_until:
                continue
            T = b5.t[j] + 300
            kb = bisect_right(close15, T) - 1
            if kb < 0 or bias[kb] != armed:
                continue
            fresh = (
                (b5.c[j] > ema5[j] and (b5.c[j - 1] <= ema5[j - 1] or j == arm_bar))
                if armed == 1
                else (b5.c[j] < ema5[j] and (b5.c[j - 1] >= ema5[j - 1] or j == arm_bar))
            )
            if not fresh:
                continue
            if adx_on and not (adx5[j] == adx5[j] and adx5[j] >= 20):
                continue
            sigs.append((j, armed))
            # skip until this position exits (computed below per slip variant; use the first variant's)
            free_until = j + 1
        for slip_name, slip_fn in DATA["slips"]:
            cands = []
            busy = -1
            for j, side in sigs:
                if j < busy:
                    continue
                a = atr5[j]
                if a != a or a <= 0:
                    continue
                entry = b5.o[j + 1] + side * slip_fn(b5.o[j + 1], tick)
                sl = entry - side * a
                be_done = False
                cur = sl
                res = None
                for k in range(j + 1, n):
                    o, h, lo = b5.o[k], b5.h[k], b5.l[k]
                    if (side == 1 and lo <= cur) or (side == -1 and h >= cur):
                        px = (min(cur, o) if side == 1 else max(cur, o)) - side * slip_fn(cur, tick)
                        res = C.Cand(
                            sym,
                            side,
                            b5.t[j + 1],
                            b5.t[k] + 300,
                            entry,
                            sl,
                            [(1.0, px, "taker")],
                            "taker",
                            "BE" if be_done else "SL",
                        )
                        break
                    if not be_done and (
                        (side == 1 and h >= entry + 0.5 * a)
                        or (side == -1 and lo <= entry - 0.5 * a)
                    ):
                        be_done, cur = True, entry
                    if (side == 1 and b5.c[k] < ema5[k]) or (side == -1 and b5.c[k] > ema5[k]):
                        if k + 1 < n:
                            px = b5.o[k + 1] - side * slip_fn(b5.o[k + 1], tick)
                            res = C.Cand(
                                sym,
                                side,
                                b5.t[j + 1],
                                b5.t[k + 1],
                                entry,
                                sl,
                                [(1.0, px, "taker")],
                                "taker",
                                "SIGNAL",
                            )
                        break
                if res is None:
                    break
                cands.append(res)
                busy = (res.t_exit - b5.t[0]) // 300  # bar index of exit
            out[(adx_on, slip_name)] = cands
    return sym, out


async def amain(args) -> None:
    b5 = await C.load_interval(args.db_host, "5m")
    b15 = await C.load_interval(args.db_host, "15m")
    specs, denied = await C.load_universe()
    names = [
        n
        for n in C.eligible(b5.keys(), specs, denied, exclude_majors=False)
        if specs[n].maker == 0 and specs[n].taker == 0
    ]
    print(f"fee-free eligible symbols: {len(names)}", file=sys.stderr)
    t0 = min(b5[n].t[0] for n in names)
    t1 = max(b5[n].t[-1] for n in names) + 300
    DATA.update(
        b5=b5,
        b15=b15,
        specs=specs,
        slips=[
            ("slip 0", lambda px, tk: 0.0),
            ("slip 1 tick", lambda px, tk: tk),
            ("slip 3 bps", lambda px, tk: px * 0.0003),
        ],
    )
    with mp.get_context("fork").Pool(4) as p:
        res = p.map(run_symbol, names, chunksize=2)
    cands: dict = {}
    for _, d in res:
        for k, lst in d.items():
            cands.setdefault(k, []).extend(lst)
    ts = C.split_time(t0, t1)
    rows, unit_rows, split_rows = [], [], []
    for key in sorted(cands, key=lambda k: (not k[0], k[1])):
        adx_on, slip = key
        lab = f"ADX {'20/20' if adx_on else 'off'} · {slip}"
        tr, sk = C.portfolio(
            cands[key], specs, risk_pct=0.01, daily_loss_pct=0.04, first_win_stop=True
        )
        rows.append(C.stat_row(lab, tr))
        split_rows += [
            C.stat_row(lab + " [IS]", [x for x in tr if x.cand.t_entry < ts]),
            C.stat_row(lab + " [OOS]", [x for x in tr if x.cand.t_entry >= ts]),
        ]
        u = C.unit_stats(cands[key], specs)
        unit_rows.append(
            [
                lab,
                u["n"],
                f"{u['win'] * 100:.0f}%",
                C.fmt_pf(u["pf"]),
                f"{u['avg_r']:+.3f}",
                f"{u['sum_r']:+.1f}",
            ]
        )
    base = cands[(True, "slip 1 tick")]
    tr_b, sk_b = C.portfolio(base, specs, risk_pct=0.01, daily_loss_pct=0.04, first_win_stop=True)
    mix: dict = {}
    for x in tr_b:
        mix.setdefault(x.cand.exit_reason, []).append(x.pnl)
    lines = [
        "# Strategy 4: VWAP / EMA11 / ADX (spec STRATEGY_VWAP_EMA_ADX.md v1)",
        "",
        f"Re-run of the 2026-11-13 test. Data: archive 5m/15m, {C.utc(t0)} to {C.utc(t1)} UTC, {len(names)} fee-free "
        f"symbols today (denylist applied; survivorship caveat: the fee-free list is today's). 300 USDT, risk 1 %, loss cap "
        f"4 %, first win stops the day, one position. Fees are 0 on these contracts. IS = first 70 % (to {C.utc(ts)}). "
        f"Previous result (2026-11-13, 53 symbols, 94 days): spec -86.8, PF 0.80; ADX off -50.3, PF 0.92; 3 bps slippage PF 0.5-0.6.",
        "",
        "## Account simulation (portfolio rules incl. first-win stop)",
        "",
        C.md_table(C.STAT_HEADERS, rows),
        "",
        "## In-sample vs out-of-sample",
        "",
        C.md_table(C.STAT_HEADERS, split_rows),
        "",
        "## Per-trade R (every signal counted, no account limits)",
        "",
        C.md_table(["Config", "Signals", "Win", "PF", "Avg R", "Sum R"], unit_rows),
        "",
        f"Baseline (ADX 20/20, 1 tick) exit mix, account skips {sk_b}:",
        "",
        C.md_table(
            ["Exit", "Trades", "Net USDT"],
            [[k, len(v), f"{sum(v):+.2f}"] for k, v in sorted(mix.items())],
        ),
        "",
        f"Monte Carlo (baseline R, 1000 reshuffles): {C.monte_carlo([x.r for x in tr_b])}",
        "",
        "## Verdict",
        "",
        "(pending)",
        "",
    ]
    p = C.write_result("s4_vwap_ema_adx", "\n".join(lines))
    print(p)
    print("\n".join(lines[:50]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    asyncio.run(amain(ap.parse_args()))
