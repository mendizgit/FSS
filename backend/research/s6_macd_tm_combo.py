"""Strategy 6: MACD triple divergence (live paper strategy) consolidated with Trend-Momentum (S5).

ANALYSIS ONLY. Uses the real `Engine` from tss.domain.macd_engine with the live paper parameters
(config/thresholds.yaml macd_paper), on the 1m archive (88 symbols, 2026-10-23 .. 2026-11-25).

Part A (filter): Trend-Momentum state at the MACD setup bar gates the MACD entry:
  - 5m EMA9 vs session VWAP (VWAP anchored at the latest of 00:00 UTC / 01:00 UTC / 09:30 NY open)
  - 5m ADX(14) regime
  - clock: first 60 min after a session open ("TM window") or not
  Each variant is a full engine re-run (skipped setups free the single position slot).
Part B (sleeve): Trend-Momentum (S5 rules, ADX >= 36, top-50 pool) on the same window and symbols,
  run as a second sleeve; reports the stacked result and the daily PnL correlation.

  uv run python research/s6_macd_tm_combo.py --db-host <tss-db-1 ip>
"""

from __future__ import annotations

import argparse
import asyncio
import multiprocessing as mp
import statistics
import sys
from bisect import bisect_right
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import common as C
import s5_trend_momentum as S5
from sqlalchemy import distinct, select
from tss.archive import store
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import HOST, MexcFuturesClient
from tss.core.settings import load_config_or_exit
from tss.domain import macd_triple_div as m
from tss.domain.macd_engine import WARMUP_BARS, Arm, Contract, Engine, build_sym
from tss.indicators import primitives as P

SYMS: list = []
PRM: m.Params
FEAT: dict[str, dict[str, list]] = {}
VARIANTS: dict[str, Any] = {}


# ------------------------------------------------------------------ features


def anchor(t: int) -> int:
    """Latest session open (00:00 UTC, 01:00 UTC, 09:30 NY) at or before t."""
    d0 = datetime.fromtimestamp(t, UTC).date()
    best = 0
    for dd in (d0 - timedelta(days=1), d0):
        for sess in S5.SESSIONS:
            o = S5.open_ts(sess, dd)
            if best < o <= t:
                best = o
    return best


def build_feat(b1: C.Bars) -> dict[str, list]:
    b5 = C.resample_complete(b1, 60, 300)
    ema = P.ema(b5.c, 9)
    vw = C.vwap_session(b5.t, b5.h, b5.l, b5.c, b5.v, anchor)
    pdi, mdi, adx = C.adx_dmi(b5.h, b5.l, b5.c, 14)
    since = [t - anchor(t) for t in b5.t]
    return {"t": b5.t, "ema": ema, "vw": vw, "adx": adx, "since": since, "pdi": pdi, "mdi": mdi}


def feat_at(name: str, T: int):
    """State from the last 5m bar closed at or before T (epoch seconds)."""
    f = FEAT.get(name)
    if not f:
        return None
    k = bisect_right(f["t"], T - 300) - 1
    if k < 0 or f["ema"][k] != f["ema"][k] or f["vw"][k] != f["vw"][k] or f["adx"][k] != f["adx"][k]:
        return None
    return {
        "up": f["ema"][k] > f["vw"][k],
        "adx": f["adx"][k],
        "since": f["since"][k] + 300,
        "pdi_gt": f["pdi"][k] > f["mdi"][k],
    }


# ------------------------------------------------------------------ gated engine


class GatedEngine(Engine):
    def __init__(self, syms, prm, use_pool, pred):
        super().__init__(syms, prm, use_pool)
        self.pred = pred
        self.tm_log: dict[tuple[str, int], dict] = {}

    def try_arm(self, sy, st, i, T, k15):
        res = super().try_arm(sy, st, i, T, k15)
        if not isinstance(res, Arm):
            return res
        f = feat_at(sy.name, T * 60)
        if f is None:
            return "TM_NODATA" if self.pred is not None else res
        self.tm_log[(sy.name, sy.mins[st.p1])] = {**f, "d": st.d}
        if self.pred is not None and not self.pred(st.d, f):
            return "TM_FILTER"
        return res


def aligned(d, f):
    return (d > 0) == f["up"]


TM_WIN = 3600
VARIANTS = {
    "A0 baseline (no filter)": None,
    "A1 ADX < 20": lambda d, f: f["adx"] < 20,
    "A2 ADX < 26": lambda d, f: f["adx"] < 26,
    "A3 ADX < 36": lambda d, f: f["adx"] < 36,
    "A4 ADX >= 26": lambda d, f: f["adx"] >= 26,
    "A5 ADX >= 36": lambda d, f: f["adx"] >= 36,
    "A6 trend-aligned (long if EMA9>VWAP, short if <)": aligned,
    "A7 counter-trend (long if EMA9<VWAP, short if >)": lambda d, f: not aligned(d, f),
    "A8 aligned + ADX >= 26": lambda d, f: aligned(d, f) and f["adx"] >= 26,
    "A9 counter-trend + ADX < 26": lambda d, f: (not aligned(d, f)) and f["adx"] < 26,
    "A10 inside TM window (60 min after a session open)": lambda d, f: f["since"] <= TM_WIN,
    "A11 outside TM window": lambda d, f: f["since"] > TM_WIN,
    "A12 TM window + aligned": lambda d, f: f["since"] <= TM_WIN and aligned(d, f),
}


def run_variant(name: str):
    pred = VARIANTS[name]
    # fresh per-symbol state: rebuild nothing, just reset the mutable fields
    for sy in SYMS:
        sy.arm = sy.pos = None
        sy.entries, sy.last_exit = {}, {}
        sy.stop_day, sy.stop_n = -1, 0
    first = min(sy.mins[0] for sy in SYMS) + WARMUP_BARS
    last = max(sy.mins[-1] for sy in SYMS) + 1
    eng = GatedEngine(SYMS, PRM, True, pred)
    eng.run(first, last)
    return name, eng.trades, dict(eng.skips), eng.tm_log, (first, last), eng.equity


# ------------------------------------------------------------------ stats


def tstats(rows: list[dict]) -> list:
    if not rows:
        return [0, "-", "-", "-", "-", "-"]
    w = [r["net"] for r in rows if r["net"] > 0]
    ls = [-r["net"] for r in rows if r["net"] < 0]
    pf = sum(w) / sum(ls) if ls else float("inf")
    net = sum(r["net"] for r in rows)
    return [
        len(rows),
        f"{len(w) / len(rows) * 100:.0f}%",
        f"{net:+.2f}",
        C.fmt_pf(pf),
        f"{statistics.fmean(r['r'] for r in rows):+.3f}",
        f"{sum(r['fees'] for r in rows):.2f}",
    ]


def max_dd(rows, start=300.0):
    eq = pk = start
    dd = 0.0
    for r in sorted(rows, key=lambda x: x["exit_t"]):
        eq += r["net"]
        pk = max(pk, eq)
        dd = max(dd, pk - eq)
    return dd


def daily(rows):
    d: dict[str, float] = {}
    for r in rows:
        d[r["exit_t"][:10]] = d.get(r["exit_t"][:10], 0.0) + r["net"]
    return d


def corr(a: dict, b: dict) -> float:
    days = sorted(set(a) | set(b))
    x = [a.get(k, 0.0) for k in days]
    y = [b.get(k, 0.0) for k in days]
    if len(days) < 3 or statistics.pstdev(x) == 0 or statistics.pstdev(y) == 0:
        return float("nan")
    mx, my = statistics.fmean(x), statistics.fmean(y)
    cov = sum((p - mx) * (q - my) for p, q in zip(x, y, strict=True)) / len(days)
    return cov / (statistics.pstdev(x) * statistics.pstdev(y))


# ------------------------------------------------------------------ main


async def amain(args) -> None:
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
    http = HttpClient({HOST: cfg.thresholds.mexc.max_requests_per_second})
    try:
        specs = await MexcFuturesClient(http).contract_specs()
    finally:
        await http.aclose()
    cts = {
        k: Contract(v.tick, v.size, v.vol_unit, v.min_vol, m.Fees(maker=v.maker, taker=v.taker))
        for k, v in specs.items()
    }
    b1 = await C.load_interval(args.db_host, "1m")
    b15 = await C.load_interval(args.db_host, "15m")
    r60 = {}
    eng_db = store.create_archive_engine(cfg.settings, cfg.thresholds.archive.database, args.db_host)
    factory = store.create_archive_session_factory(eng_db)
    k = store.KlineArchive

    async def rows(sym, itv):
        stmt = (
            select(k.open_time, k.open, k.high, k.low, k.close, k.volume, k.amount)
            .where(k.symbol == sym, k.interval == itv)
            .order_by(k.open_time)
        )
        async with factory() as s:
            return [tuple(r) for r in (await s.execute(stmt)).all()]

    names = [n for n in sorted(b1) if not cfg.denylist.is_denied(n) and n in cts]
    for n in names:
        r1, r15, r60_ = await rows(n, "1m"), await rows(n, "15m"), await rows(n, "1h")
        if len(r1) < WARMUP_BARS + 100 or len(r15) < 200 or len(r60_) < 300:
            continue
        SYMS.append(build_sym(n, cts[n], r1, r15, r60_, PRM, gates=True))
        FEAT[n] = build_feat(b1[n])
    await eng_db.dispose()
    print(f"symbols {len(SYMS)}", file=sys.stderr)

    with mp.get_context("fork").Pool(4) as p:
        res = p.map(run_variant, list(VARIANTS), chunksize=1)
    out = {r[0]: r for r in res}
    first, last = out["A0 baseline (no filter)"][4]
    t0, t1 = first * 60, last * 60
    days = (t1 - t0) / 86400
    ts = C.split_time(t0, t1)
    ts_iso = datetime.fromtimestamp(ts, UTC).isoformat()

    rows_a, rows_split, rows_skip = [], [], []
    for name in VARIANTS:
        _, tr, skips, _, _, eq = out[name]
        rows_a.append([name] + tstats(tr) + [f"{max_dd(tr):.1f}", f"{eq:.1f}"])
        rows_split.append(
            [name]
            + tstats([r for r in tr if r["entry_t"] < ts_iso])[:4]
            + tstats([r for r in tr if r["entry_t"] >= ts_iso])[:4]
        )
        rows_skip.append([name, skips.get("TM_FILTER", 0), skips.get("TM_NODATA", 0)])
    hdr_a = ["Variant", "Trades", "Win", "Net USDT", "PF", "Avg R", "Fees", "Max DD", "End equity"]
    hdr_s = ["Variant", "IS n", "IS win", "IS net", "IS PF", "OOS n", "OOS win", "OOS net", "OOS PF"]

    # diagnostic: baseline trades by TM state at entry
    base_tr, base_log = out["A0 baseline (no filter)"][1], out["A0 baseline (no filter)"][3]
    seg = {"aligned": [], "counter": [], "ADX<20": [], "ADX20-36": [], "ADX>=36": [], "TM window": [], "outside": []}
    for r in base_tr:
        # nearest log entry for this symbol (setup keyed by P1 minute): match by symbol and entry time
        cands = [(kk, v) for kk, v in base_log.items() if kk[0] == r["symbol"]]
        et = int(datetime.fromisoformat(r["entry_t"]).timestamp()) // 60
        if not cands:
            continue
        kk, f = min(cands, key=lambda kv: abs(kv[0][1] - et) if kv[0][1] <= et else 10**9)
        seg["aligned" if (f["d"] > 0) == f["up"] else "counter"].append(r)
        seg["ADX<20" if f["adx"] < 20 else "ADX20-36" if f["adx"] < 36 else "ADX>=36"].append(r)
        seg["TM window" if f["since"] <= TM_WIN else "outside"].append(r)
    rows_seg = [[k_] + tstats(v)[:5] for k_, v in seg.items()]

    # Part B: TM sleeve on the same window
    b5s = {n: C.resample_complete(b1[n], 60, 300) for n in FEAT}
    pool = C.build_pool(b15, 50, gates=False)
    S5.DATA.update(b5=b5s, specs=specs, pool=pool)
    names_b = [n for n in b5s if len(b5s[n]) >= 2000 or True]
    with mp.get_context("fork").Pool(4) as p:
        res_b = p.map(S5.run_symbol, names_b, chunksize=2)
    ev = [c_ for _, lst in res_b for c_ in lst if c_.t_entry >= t0]
    sel = S5.select(ev, 36, False, S5.SESSIONS)
    tr_tm, sk_tm = C.portfolio(sel, specs, risk_pct=0.01, daily_loss_pct=0.03)
    tm_rows = [
        {
            "net": x.pnl,
            "r": x.r,
            "fees": getattr(x, "fees", 0.0),
            "exit_t": datetime.fromtimestamp(x.cand.t_exit, UTC).isoformat(),
            "entry_t": datetime.fromtimestamp(x.cand.t_entry, UTC).isoformat(),
        }
        for x in tr_tm
    ]
    macd_rows = base_tr
    comb = macd_rows + tm_rows
    dm, dt = daily(macd_rows), daily(tm_rows)
    sleeve_rows = [
        ["MACD paper (live params)"] + tstats(macd_rows) + [f"{max_dd(macd_rows):.1f}"],
        ["Trend-Momentum ADX>=36 (same window)"] + tstats(tm_rows) + [f"{max_dd(tm_rows):.1f}"],
        ["Stacked, independent 300 USDT sleeves"] + tstats(comb) + [f"{max_dd(comb, 600.0):.1f}"],
    ]
    best = max(
        (n for n in VARIANTS if len(out[n][1]) >= 15),
        key=lambda n: sum(r["net"] for r in out[n][1]),
    )

    L = [
        "# Strategy 6: MACD triple divergence + Trend-Momentum consolidation",
        "",
        f"Engine: the live `Engine` with the paper parameters from `thresholds.yaml` (movers pool on, levels {'on' if PRM.require_level else 'off'}, "
        f"slippage {PRM.slippage_ticks} tick, loss cap {PRM.daily_loss_pct}), {len(SYMS)} symbols, 1m archive "
        f"{C.utc(t0)} to {C.utc(t1)} UTC ({days:.0f} days). IS = first 70 % (to {C.utc(ts)}). Trend-Momentum state: 5m EMA9 vs VWAP anchored at "
        "the latest of the three session opens (00:00 UTC, 01:00 UTC, 09:30 New York), 5m ADX14, minutes since that open; read from 5m bars closed "
        "before the setup bar. Every row is a full engine re-run, so a skipped setup frees the one-position slot for the next.",
        "",
        "## Part A: Trend-Momentum conditions as an entry gate on MACD",
        "",
        C.md_table(hdr_a, rows_a),
        "",
        "## In-sample / out-of-sample",
        "",
        C.md_table(hdr_s, rows_split),
        "",
        "## Baseline trades split by Trend-Momentum state at entry (diagnostic, no re-run)",
        "",
        C.md_table(["State", "Trades", "Win", "Net USDT", "PF", "Avg R"], rows_seg),
        "",
        "## Part B: Trend-Momentum as a second sleeve next to MACD",
        "",
        C.md_table(["Sleeve", "Trades", "Win", "Net USDT", "PF", "Avg R", "Fees", "Max DD"], sleeve_rows),
        "",
        f"Daily PnL correlation MACD vs Trend-Momentum: {corr(dm, dt):+.2f} over {len(set(dm) | set(dt))} days. TM account skips: {sk_tm}.",
        "",
        f"Filter counts (setups blocked): {', '.join(f'{r[0].split()[0]}={r[1]}' for r in rows_skip)}.",
        "",
        f"Best variant by net with >= 15 trades: **{best}**.",
        "",
        "## Verdict",
        "",
        "(pending)",
        "",
    ]
    p = C.write_result("s6_macd_tm_combo", "\n".join(L))
    print(p)
    print("\n".join(L[:80]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    asyncio.run(amain(ap.parse_args()))
