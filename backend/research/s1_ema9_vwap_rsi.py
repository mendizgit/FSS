"""Strategy 1 backtest: EMA9 / VWAP trend (1h) + RSI reversion + MSB entry (15m / 5m).

Spec: agent-kit/reference/STRATEGY_EMA9_VWAP_RSI.md (v1.2). ANALYSIS ONLY (archive, read-only).

  uv run python research/s1_ema9_vwap_rsi.py --db-host <tss-db-1 ip>

Data: archive 5m + 15m + 1h, 2026-08-02 .. 2026-11-05 (the 5m archive stops there).
Replay rules: closed bars only; 1h trend read from 1h bars closed at or before the entry bar
close; entry at the next 5m open + 1 tick slippage; SL/BE/trend-flip exits on 5m bars; SL before
TP in the same bar; stop and trend-flip exits are taker with 1 tick slippage, TP is a maker limit.
Pool: top-50 by 24h turnover + spec gates, required at the ENTRY bar (a momentary gate cannot be
kept through a multi-bar setup, so 'cancel on pool exit' is not applied; deviation noted).
"""

from __future__ import annotations

import argparse
import asyncio
import math
import multiprocessing as mp
import statistics
import sys
from bisect import bisect_right
from dataclasses import dataclass, field

import common as C
from tss.indicators import primitives as P

NAN = math.nan
DATA: dict = {}

RSI_LEN, EMA_LEN, ATR_LEN, PIV = 14, 9, 14, 2
RSI_WINDOW, MSB_WINDOW = 10, 6
SL_MIN_ATR, SL_MAX_ATR = 0.5, 2.0
SLIP_TICKS = 1


@dataclass
class TF:
    name: str
    step: int
    t: list[int]
    o: list[float]
    h: list[float]
    l: list[float]  # noqa: E741
    c: list[float]
    ema: list[float]
    rsi: list[float]
    atr: list[float]
    ph: list[float]  # last confirmed pivot high value at/ before bar
    pl: list[float]
    k: list[float] = field(default_factory=list)
    d: list[float] = field(default_factory=list)


def make_tf(name: str, step: int, b: C.Bars, stoch: bool) -> TF:
    ema = P.ema(b.c, EMA_LEN)
    rsi = P.rsi(b.c, RSI_LEN)
    atr = P.atr(b.h, b.l, b.c, ATR_LEN)

    def carry(src: list[float]) -> list[float]:
        out, cur = [], NAN
        for x in src:
            if x == x:
                cur = x
            out.append(cur)
        return out

    ph = carry(P.pivot_high(b.h, PIV, PIV))
    pl = carry(P.pivot_low(b.l, PIV, PIV))
    tf = TF(name, step, b.t, b.o, b.h, b.l, b.c, ema, rsi, atr, ph, pl)
    if stoch:
        tf.k, tf.d = P.stoch_rsi(b.c, 14, 14, 3, 3)
    return tf


def trend_1h(b: C.Bars) -> tuple[list[int], list[int]]:
    """(close times, trend state) per closed 1h bar: +1 EMA9 > VWAP24h, -1 below, 0 otherwise."""
    ema = P.ema(b.c, EMA_LEN)
    tp = [(b.h[i] + b.l[i] + b.c[i]) / 3.0 for i in range(len(b))]
    n = len(b)
    state = [0] * n
    pv = [tp[i] * b.v[i] for i in range(n)]
    cpv = [0.0]
    cv = [0.0]
    for i in range(n):
        cpv.append(cpv[-1] + pv[i])
        cv.append(cv[-1] + b.v[i])
    for i in range(23, n):
        vol = cv[i + 1] - cv[i - 23]
        if vol <= 0 or ema[i] != ema[i]:
            continue
        vw = (cpv[i + 1] - cpv[i - 23]) / vol
        state[i] = 1 if ema[i] > vw else -1 if ema[i] < vw else 0
    return [t + 3600 for t in b.t], state


class Machine:
    __slots__ = ("state", "d", "ext", "dip_i", "msb", "rec_i")

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.state = 0  # 0 IDLE, 1 DIP, 2 RECLAIMED
        self.d = 0
        self.ext = NAN
        self.dip_i = -1
        self.msb = NAN
        self.rec_i = -1


def step(m: Machine, tf: TF, i: int, trend: int, os_: float, need_stoch: bool) -> bool:
    """Advance one closed entry-TF bar. True = ENTRY signal on this bar."""
    if m.state and trend != m.d:
        m.reset()
    if trend == 0:
        return False
    d = trend
    r = tf.rsi[i]
    if r != r:
        return False
    ob = 100.0 - os_
    dip = r <= os_ if d == 1 else r >= ob
    if m.state == 0:
        if dip:
            m.state, m.d, m.dip_i = 1, d, i
            m.ext = tf.l[i] if d == 1 else tf.h[i]
            m.msb = tf.ph[i] if d == 1 else tf.pl[i]
        return False
    if m.state == 1:
        if d == 1 and tf.l[i] < m.ext:
            m.ext = tf.l[i]
        elif d == -1 and tf.h[i] > m.ext:
            m.ext = tf.h[i]
        if dip:
            m.dip_i = i
        cross = (
            tf.c[i] > tf.ema[i] and tf.c[i - 1] <= tf.ema[i - 1]
            if d == 1
            else tf.c[i] < tf.ema[i] and tf.c[i - 1] >= tf.ema[i - 1]
        )
        back = r > os_ if d == 1 else r < ob
        if cross and back and i - m.dip_i <= RSI_WINDOW:
            m.state, m.rec_i = 2, i
        elif i - m.dip_i > RSI_WINDOW:
            m.reset()
            return False
        else:
            return False
    if m.state == 2:
        if dip:  # new RSI dip after the reclaim -> back to DIP with a new extreme
            m.state, m.dip_i = 1, i
            m.ext = tf.l[i] if d == 1 else tf.h[i]
            m.msb = tf.ph[i] if d == 1 else tf.pl[i]
            return False
        if i - m.rec_i > MSB_WINDOW:
            m.reset()
            return False
        if m.msb != m.msb:
            return False
        ok = (
            tf.c[i] > m.msb and tf.c[i] > tf.ema[i]
            if d == 1
            else tf.c[i] < m.msb and tf.c[i] < tf.ema[i]
        )
        if ok and need_stoch:
            kk, dd = tf.k[i], tf.d[i]
            ok = kk == kk and dd == dd and (kk > dd if d == 1 else kk < dd)
        return ok
    return False


@dataclass
class Signal:
    j: int  # 5m bar index whose close triggered (entry = open of j + 1)
    d: int
    tf: str
    ext: float
    atr: float


def scan(
    sym: str,
    t5: TF,
    t15: TF,
    tr5: list[int],
    tr15: list[int],
    os_: float,
    tfs: str,
    stoch: bool,
    pool_fn,
) -> list[Signal]:
    m5, m15 = Machine(), Machine()
    out: list[Signal] = []
    i15 = 0
    n15 = len(t15.t)
    for j in range(60, len(t5.t) - 1):
        T = t5.t[j] + 300
        hit15 = False
        if tfs in ("15m", "both"):
            while i15 + 1 < n15 and t15.t[i15 + 1] + 900 <= T:
                i15 += 1
            if i15 > 60 and t15.t[i15] + 900 == T:
                hit15 = step(m15, t15, i15, tr15[i15], os_, False)
        hit5 = False
        if tfs in ("5m", "both"):
            hit5 = step(m5, t5, j, tr5[j], os_, stoch)
        if (hit15 or hit5) and pool_fn(T):
            if hit15:
                out.append(Signal(j, m15.d, "15m", m15.ext, t15.atr[i15]))
            else:
                out.append(Signal(j, m5.d, "5m", m5.ext, t5.atr[j]))
            m5.reset()
            m15.reset()
        elif hit15 or hit5:  # setup completed outside the pool: dropped, machines reset
            m5.reset()
            m15.reset()
    return out


def exit_sim(
    sym: str, sig: Signal, b5: C.Bars, tr_open: list[int], tick: float, taker: float, tp_r: float
) -> C.Cand | None:
    j = sig.j + 1
    d = sig.d
    entry = b5.o[j] + d * SLIP_TICKS * tick
    sl_raw = sig.ext - d * tick
    dist = (entry - sl_raw) * d
    if dist <= 0:
        return None
    if dist < SL_MIN_ATR * sig.atr:
        dist = SL_MIN_ATR * sig.atr
    elif dist > SL_MAX_ATR * sig.atr:
        return None
    sl = entry - d * dist
    tp = entry + d * tp_r * dist
    init_sl = sl
    be_buf = 2 * taker * entry + tick
    n = len(b5.t)
    for k in range(j, n):
        o, h, lo = b5.o[k], b5.h[k], b5.l[k]
        if k > j and tr_open[k] == -d:  # 1h trend flipped against the position
            px = o - d * SLIP_TICKS * tick
            return C.Cand(
                sym,
                d,
                b5.t[j],
                b5.t[k],
                entry,
                init_sl,
                [(1.0, px, "taker")],
                "taker",
                "TREND_FLIP",
                tag={"tf": sig.tf},
            )
        if (d == 1 and lo <= sl) or (d == -1 and h >= sl):
            px = (min(sl, o) if d == 1 else max(sl, o)) - d * SLIP_TICKS * tick
            reason = "BE" if sl != init_sl else "SL"
            return C.Cand(
                sym,
                d,
                b5.t[j],
                b5.t[k] + 300,
                entry,
                init_sl,
                [(1.0, px, "taker")],
                "taker",
                reason,
                tag={"tf": sig.tf},
            )
        if (d == 1 and h >= tp) or (d == -1 and lo <= tp):
            return C.Cand(
                sym,
                d,
                b5.t[j],
                b5.t[k] + 300,
                entry,
                init_sl,
                [(1.0, tp, "maker")],
                "taker",
                "TP",
                tag={"tf": sig.tf},
            )
        if sl == init_sl and ((d == 1 and h >= entry + dist) or (d == -1 and lo <= entry - dist)):
            sl = entry + d * be_buf
    return None


def run_symbol(sym: str):
    b5, b15, b1h = DATA["b5"][sym], DATA["b15"][sym], DATA["b1h"][sym]
    sp = DATA["specs"][sym]
    t_end = b5.t[-1] + 300
    if len(b5) < 500 or len(b15) < 200 or len(b1h) < 60:
        return sym, {}
    b15 = _trim(b15, t_end, 900)
    b1h = _trim(b1h, t_end, 3600)
    t5 = make_tf("5m", 300, b5, True)
    t15 = make_tf("15m", 900, b15, False)
    close1h, st1h = trend_1h(b1h)

    def trend_at(T: int) -> int:
        k = bisect_right(close1h, T) - 1
        return st1h[k] if k >= 0 else 0

    tr5 = [trend_at(b5.t[j] + 300) for j in range(len(b5))]
    tr15 = [trend_at(b15.t[i] + 900) for i in range(len(b15))]
    tr_open = [trend_at(b5.t[k]) for k in range(len(b5))]
    pool = DATA["pool"]
    use_pool = DATA["use_pool"]
    pool_fn = (lambda T: C.pool_ok(pool, sym, T)) if use_pool else (lambda T: True)
    out: dict = {}
    for os_ in DATA["os_list"]:
        for tfs, stoch in (
            ("15m", False),
            ("5m", True),
            ("5m", False),
            ("both", True),
            ("both", False),
        ):
            sigs = scan(sym, t5, t15, tr5, tr15, os_, tfs, stoch, pool_fn)
            for tp_r in DATA["tp_list"]:
                lst = []
                for s in sigs:
                    c = exit_sim(sym, s, b5, tr_open, sp.tick, sp.taker, tp_r)
                    if c:
                        lst.append(c)
                out[(os_, tfs, stoch, tp_r)] = lst
    return sym, out


def _trim(b: C.Bars, t_end: int, step_s: int) -> C.Bars:
    k = bisect_right(b.t, t_end - step_s)
    r = C.Bars()
    r.t, r.o, r.h, r.l, r.c, r.v, r.a = (x[:k] for x in (b.t, b.o, b.h, b.l, b.c, b.v, b.a))
    return r


async def amain(args: argparse.Namespace) -> None:
    b5 = await C.load_interval(args.db_host, "5m")
    b15 = await C.load_interval(args.db_host, "15m")
    b1h = await C.load_interval(args.db_host, "1h")
    specs, denied = await C.load_universe()
    names = C.eligible(b5.keys(), specs, denied)
    print(
        f"symbols: {len(names)} of {len(b5)} archived (denied/missing/majors dropped)",
        file=sys.stderr,
    )
    t0 = min(b.t[0] for n, b in b5.items() if n in names)
    t1 = max(b.t[-1] for n, b in b5.items() if n in names) + 300
    print("building pool...", file=sys.stderr)
    pool = C.build_pool(b15, 50, gates=args.pool == "gate")
    DATA.update(
        b5=b5,
        b15=b15,
        b1h=b1h,
        specs=specs,
        pool=pool,
        use_pool=args.pool != "none",
        os_list=(30, 35, 40),
        tp_list=(1.5, 2.0, 3.0),
    )
    with mp.get_context("fork").Pool(4) as p:
        res = p.map(run_symbol, names, chunksize=4)
    cands: dict = {}
    for _, d in res:
        for k, lst in d.items():
            cands.setdefault(k, []).extend(lst)
    ts = C.split_time(t0, t1)
    rows, rows_is, rows_oos, unit_rows = [], [], [], []
    best = None
    for key in sorted(cands):
        os_, tfs, stoch, tp_r = key
        label = f"RSI {os_}/{100 - os_} · {tfs}{' +stoch' if stoch and tfs != '15m' else ''} · TP {tp_r}R"
        if tfs == "15m" and stoch:
            continue
        tr, skips = C.portfolio(cands[key], specs, risk_pct=0.01, daily_loss_pct=0.03)
        rows.append(C.stat_row(label, tr))
        a = [x for x in tr if x.cand.t_entry < ts]
        b = [x for x in tr if x.cand.t_entry >= ts]
        rows_is.append(C.stat_row(label + " [IS]", a))
        rows_oos.append(C.stat_row(label + " [OOS]", b))
        u = C.unit_stats(cands[key], specs)
        unit_rows.append(
            [
                label,
                u["n"],
                f"{u['win'] * 100:.0f}%",
                C.fmt_pf(u["pf"]),
                f"{u['avg_r']:+.3f}",
                f"{u['sum_r']:+.1f}",
            ]
        )
        sa = C.stats_line(a)
        if sa["n"] >= 20 and (best is None or sa["pf"] > best[0]):
            best = (sa["pf"], key, label)
    lines = [
        "# Strategy 1: EMA9 / VWAP / RSI (spec STRATEGY_EMA9_VWAP_RSI.md v1.2)",
        "",
        f"Data: archive 5m/15m/1h, {C.utc(t0)} to {C.utc(t1)} UTC, {len(names)} symbols "
        f"(denylist + tradfi zones + BTC/ETH/BNB removed). Account 300 USDT, risk 1 % of start-of-day "
        f"equity, daily loss cap 3 %, one position at a time, per-symbol fees from today's contract "
        f"detail, 1 tick slippage on market/stop fills. Pool gate at the entry bar: "
        f"{ {'none': 'OFF (all archived symbols)', 'rank': 'top-50 by 24h turnover only (no mover gates)', 'gate': 'top-50 turnover + spec mover gates'}[args.pool] }. IS = first 70 % of the period "
        f"(to {C.utc(ts)}), OOS = last 30 %.",
        "",
        "## Grid, full period (account simulation)",
        "",
        C.md_table(C.STAT_HEADERS, rows),
        "",
        "## Grid, per-trade R statistics (every signal counted, no account limits)",
        "",
        C.md_table(["Config", "Signals", "Win", "PF", "Avg R", "Sum R"], unit_rows),
        "",
        "## In-sample vs out-of-sample (account simulation)",
        "",
        C.md_table(
            C.STAT_HEADERS, [x for pair in zip(rows_is, rows_oos, strict=True) for x in pair]
        ),
        "",
    ]
    if best:
        key = best[1]
        tr, _ = C.portfolio(cands[key], specs, risk_pct=0.01, daily_loss_pct=0.03)
        oos = [x for x in tr if x.cand.t_entry >= ts]
        mix: dict[str, list[float]] = {}
        for x in tr:
            mix.setdefault(x.cand.exit_reason, []).append(x.pnl)
        bytf: dict[str, list[C.Cand]] = {}
        for c in cands[key]:
            bytf.setdefault(c.tag["tf"], []).append(c)
        lines += [
            f"## Best in-sample config: {best[2]} (IS PF {best[0]:.2f})",
            "",
            "Selected on the in-sample period only; the out-of-sample row is the honest result.",
            "",
            C.md_table(C.STAT_HEADERS, [C.stat_row("full", tr), C.stat_row("OOS only", oos)]),
            "",
            "Exit mix (full period):",
            "",
            C.md_table(
                ["Exit", "Trades", "Net USDT"],
                [[k, len(v), f"{sum(v):+.2f}"] for k, v in sorted(mix.items())],
            ),
            "",
            "Per entry timeframe (per-trade R, unlimited):",
            "",
            C.md_table(
                ["TF", "Signals", "Win", "PF", "Avg R"],
                [
                    [k, u["n"], f"{u['win'] * 100:.0f}%", C.fmt_pf(u["pf"]), f"{u['avg_r']:+.3f}"]
                    for k, v in sorted(bytf.items())
                    for u in [C.unit_stats(v, specs)]
                ],
            ),
            "",
            f"Monte Carlo (1000 reshuffles of this config's R, 1 % risk per R): "
            f"{C.monte_carlo([x.r for x in tr])}",
            "",
        ]
    lines += ["## Verdict", "", "(pending)", ""]
    p = C.write_result(f"s1_ema9_vwap_rsi_{args.pool}", "\n".join(lines))
    print(p)
    print("\n".join(lines[:60]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    ap.add_argument("--pool", choices=("gate", "rank", "none"), default="rank")
    asyncio.run(amain(ap.parse_args()))
