"""Shared harness for the offline strategy research (backend/research/).

ANALYSIS ONLY. Reads the archive database (read-only) and one public MEXC contract-detail call.
No orders, no private endpoints, no writes to any database. Not part of the Docker image and
never imported by the running worker/api, so it cannot interrupt any TSS process.

Provides: archive loading (pickle cache in a scratch dir), universe + denylist, movers-pool
reconstruction, indicators missing from tss.indicators (ADX/DMI), a fee-aware one-position
portfolio simulator (300 USDT, start-of-day risk sizing, daily loss cap), R-unit statistics,
70/30 in-sample/out-of-sample split, Monte Carlo reshuffle and a markdown table helper.
"""

from __future__ import annotations

import math
import os
import pickle
import random
import statistics
import sys
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import distinct, select

from tss.archive import store
from tss.clients.http import HttpClient
from tss.clients.mexc_futures import HOST, ContractSpec, MexcFuturesClient
from tss.core.settings import load_config_or_exit

NAN = math.nan
CACHE_DIR = Path(
    os.environ.get(
        "RESEARCH_CACHE",
        "/tmp/claude-1000/-home-levismarcus-Documents-Development-trading-signal-system/"
        "9b5adeb1-89fc-48d3-b875-de3eb0e6401a/scratchpad/cache",
    )
)
RESULTS_DIR = Path(__file__).resolve().parent / "results"
ALWAYS_EXCLUDED = {"BTC_USDT", "ETH_USDT", "BNB_USDT"}  # specs 01-03 (§1.1)


# ------------------------------------------------------------------ data


@dataclass
class Bars:
    """Closed bars, oldest first. t = open time (epoch seconds)."""

    t: list[int] = field(default_factory=list)
    o: list[float] = field(default_factory=list)
    h: list[float] = field(default_factory=list)
    l: list[float] = field(default_factory=list)  # noqa: E741
    c: list[float] = field(default_factory=list)
    v: list[float] = field(default_factory=list)
    a: list[float] = field(default_factory=list)  # turnover USDT

    def __len__(self) -> int:
        return len(self.t)


def _to_bars(rows: Iterable[tuple[Any, ...]]) -> Bars:
    b = Bars()
    for r in rows:
        b.t.append(int(r[0].timestamp()))
        b.o.append(float(r[1]))
        b.h.append(float(r[2]))
        b.l.append(float(r[3]))
        b.c.append(float(r[4]))
        b.v.append(float(r[5] or 0.0))
        b.a.append(float(r[6] or 0.0))
    return b


async def load_interval(db_host: str, interval: str, use_cache: bool = True) -> dict[str, Bars]:
    """All archived symbols for one interval (cached as a pickle in the scratch dir)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{interval}.pkl"
    if use_cache and cache.exists():
        with cache.open("rb") as f:
            out: dict[str, Bars] = pickle.load(f)
        return out
    cfg = load_config_or_exit()
    engine = store.create_archive_engine(cfg.settings, cfg.thresholds.archive.database, db_host)
    factory = store.create_archive_session_factory(engine)
    k = store.KlineArchive
    out = {}
    async with factory() as session:
        names = sorted(
            (
                await session.execute(select(distinct(k.symbol)).where(k.interval == interval))
            ).scalars()
        )
        for n, name in enumerate(names):
            stmt = (
                select(k.open_time, k.open, k.high, k.low, k.close, k.volume, k.amount)
                .where(k.symbol == name, k.interval == interval)
                .order_by(k.open_time)
            )
            out[name] = _to_bars((await session.execute(stmt)).all())
            if n % 40 == 0:
                print(f"  loaded {interval} {n}/{len(names)}", file=sys.stderr)
    await engine.dispose()
    with cache.open("wb") as f:
        pickle.dump(out, f)
    return out


async def load_universe() -> tuple[dict[str, ContractSpec], set[str]]:
    """Today's contract specs (fees, tick, sizes, zones) and the denied symbols
    (config/denylist.yaml symbols + suffixes + tradfi zone rule). Symbols without specs are
    absent from the first dict and must be skipped (no guessed fees)."""
    cfg = load_config_or_exit()
    http = HttpClient({HOST: cfg.thresholds.mexc.max_requests_per_second})
    try:
        specs = await MexcFuturesClient(http).contract_specs()
    finally:
        await http.aclose()
    denied = {s for s, sp in specs.items() if cfg.denylist.is_denied(s, sp.zones)}
    return specs, denied


def eligible(
    names: Iterable[str],
    specs: dict[str, ContractSpec],
    denied: set[str],
    exclude_majors: bool = True,
) -> list[str]:
    out = []
    for n in names:
        if n not in specs or n in denied:
            continue
        if exclude_majors and n in ALWAYS_EXCLUDED:
            continue
        out.append(n)
    return sorted(out)


# ------------------------------------------------------------------ movers pool


def build_pool(b15: dict[str, Bars], top_n: int = 50, gates: bool = True) -> dict[str, set[int]]:
    """Movers-pool membership per symbol: set of 15m open times (epoch) at which the symbol was
    in the pool when that bar closed. top-N by rolling 24h turnover among all archived symbols;
    gates (spec): |15m change| >= 1.5 %, RVOL >= 1.5 vs median of previous 96 bars, 24h
    turnover >= 1M USDT. The OI floor is not reconstructable (documented)."""
    per_ts: dict[int, list[tuple[float, str]]] = defaultdict(list)
    gate_ok: dict[str, set[int]] = {}
    for sym, b in b15.items():
        amt = b.a
        ok: set[int] = set()
        roll = 0.0
        for i in range(len(b)):
            roll += amt[i]
            if i >= 96:
                roll -= amt[i - 96]
            if i < 96:
                continue
            per_ts[b.t[i]].append((roll, sym))
            if gates:
                o_, c_ = b.o[i], b.c[i]
                chg = abs(c_ - o_) / o_ * 100 if o_ else 0.0
                med = statistics.median(amt[i - 96 : i])
                if chg >= 1.5 and med > 0 and amt[i] / med >= 1.5 and roll >= 1_000_000:
                    ok.add(b.t[i])
            else:
                ok.add(b.t[i])
        gate_ok[sym] = ok
    pool: dict[str, set[int]] = {s: set() for s in b15}
    for ts, lst in per_ts.items():
        lst.sort(reverse=True)
        for _, sym in lst[:top_n]:
            if ts in gate_ok[sym]:
                pool[sym].add(ts)
    return pool


def pool_ok(pool: dict[str, set[int]], sym: str, T: int) -> bool:
    """In the pool at the last 15m bar closed at or before T (T = a bar-close time, epoch s)."""
    return ((T // 900) * 900 - 900) in pool.get(sym, ())


# ------------------------------------------------------------------ indicators


def adx_dmi(
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],
    n: int = 14,  # noqa: E741
) -> tuple[list[float], list[float], list[float]]:
    """Wilder DMI/ADX as ta.dmi(n, n): returns (plus_di, minus_di, adx)."""
    size = len(c)
    pdi = [NAN] * size
    mdi = [NAN] * size
    adx = [NAN] * size
    if size < 2 * n + 2:
        return pdi, mdi, adx
    tr_s = p_s = m_s = 0.0
    dx_buf: list[float] = []
    adx_prev = NAN
    for i in range(1, size):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm = up if up > dn and up > 0 else 0.0
        mdm = dn if dn > up and dn > 0 else 0.0
        tr = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        if i <= n:
            tr_s += tr
            p_s += pdm
            m_s += mdm
            if i < n:
                continue
        else:
            tr_s = tr_s - tr_s / n + tr
            p_s = p_s - p_s / n + pdm
            m_s = m_s - m_s / n + mdm
        if tr_s <= 0:
            continue
        pdi[i], mdi[i] = 100 * p_s / tr_s, 100 * m_s / tr_s
        den = pdi[i] + mdi[i]
        dx = 100 * abs(pdi[i] - mdi[i]) / den if den else 0.0
        if math.isnan(adx_prev):
            dx_buf.append(dx)
            if len(dx_buf) == n:
                adx_prev = sum(dx_buf) / n
                adx[i] = adx_prev
        else:
            adx_prev = (adx_prev * (n - 1) + dx) / n
            adx[i] = adx_prev
    return pdi, mdi, adx


def vwap_session(
    t: Sequence[int],
    h: Sequence[float],
    l: Sequence[float],
    c: Sequence[float],  # noqa: E741
    v: Sequence[float],
    anchor: Callable[[int], int],
) -> list[float]:
    """Volume-weighted hlc3 price reset whenever anchor(t) changes (cumulative per session)."""
    out = [NAN] * len(t)
    key = None
    pv = vol = 0.0
    for i in range(len(t)):
        k = anchor(t[i])
        if k != key:
            key, pv, vol = k, 0.0, 0.0
        tp = (h[i] + l[i] + c[i]) / 3.0
        pv += tp * v[i]
        vol += v[i]
        out[i] = pv / vol if vol > 0 else NAN
    return out


def utc_day(t: int) -> int:
    return t // 86400


def resample(b: Bars, step: int) -> Bars:
    """Aggregate closed bars into `step`-second buckets aligned to the epoch (partial buckets
    at the data edges are dropped). Used to build 5m from 1m and daily from 1h."""
    out = Bars()
    cur = None
    for i in range(len(b)):
        k = b.t[i] // step * step
        if k != cur:
            cur = k
            out.t.append(k)
            out.o.append(b.o[i])
            out.h.append(b.h[i])
            out.l.append(b.l[i])
            out.c.append(b.c[i])
            out.v.append(0.0)
            out.a.append(0.0)
        out.h[-1] = max(out.h[-1], b.h[i])
        out.l[-1] = min(out.l[-1], b.l[i])
        out.c[-1] = b.c[i]
        out.v[-1] += b.v[i]
        out.a[-1] += b.a[i]
    return out


def resample_complete(b: Bars, base: int, step: int) -> Bars:
    """resample() that keeps only buckets with all step/base bars present."""
    per = step // base
    counts: dict[int, int] = defaultdict(int)
    for t in b.t:
        counts[t // step * step] += 1
    full = resample(b, step)
    keep = [i for i, t in enumerate(full.t) if counts[t] == per]
    res = Bars()
    for i in keep:
        res.t.append(full.t[i])
        res.o.append(full.o[i])
        res.h.append(full.h[i])
        res.l.append(full.l[i])
        res.c.append(full.c[i])
        res.v.append(full.v[i])
        res.a.append(full.a[i])
    return res


def idx_at_or_before(times: Sequence[int], t: int) -> int:
    """Index of the last element <= t (-1 if none)."""
    return bisect_right(times, t) - 1


def round_tick(x: float, tick: float) -> float:
    return round(round(x / tick) * tick, 12)


# ------------------------------------------------------------------ candidates + portfolio


@dataclass
class Cand:
    """One simulated trade, independent of the account (the portfolio pass sizes it).

    legs = exit legs (fraction of the position, price, 'maker'|'taker'), fractions sum to 1.
    sl = the initial stop (risk basis for sizing). entry_kind = fee type of the entry fill."""

    sym: str
    side: int  # +1 long, -1 short
    t_entry: int
    t_exit: int
    entry: float
    sl: float
    legs: list[tuple[float, float, str]]
    entry_kind: str = "taker"
    exit_reason: str = ""
    risk_factor: float = 1.0
    tag: dict[str, Any] = field(default_factory=dict)


def r_net(c: Cand, fees: tuple[float, float]) -> float:
    """Net result in R (initial risk = |entry - sl|), fees included. fees = (maker, taker)."""
    risk = abs(c.entry - c.sl)
    if risk <= 0:
        return 0.0
    fee = {"maker": fees[0], "taker": fees[1]}
    gross = sum(f * c.side * (px - c.entry) for f, px, _ in c.legs)
    cost = c.entry * fee[c.entry_kind] + sum(f * px * fee[k] for f, px, k in c.legs)
    return (gross - cost) / risk


@dataclass
class Trade:
    cand: Cand
    pnl: float
    fees: float
    risk_usd: float
    equity_after: float

    @property
    def r(self) -> float:
        return self.pnl / self.risk_usd if self.risk_usd else 0.0


def portfolio(
    cands: Sequence[Cand],
    specs: dict[str, ContractSpec],
    start: float = 300.0,
    risk_pct: float = 0.01,
    daily_loss_pct: float | None = 0.03,
    max_leverage: float = 10.0,
    first_win_stop: bool = False,
    max_concurrent_one: bool = True,
    max_trades_per_day: int | None = None,
) -> tuple[list[Trade], dict[str, int]]:
    """Sequential account simulation in entry-time order. One position at a time (account-wide),
    risk = start-of-day equity x risk_pct x cand.risk_factor, qty = risk / (|entry-sl| + round
    trip taker fee per unit), contracts floored to volUnit, skip below minVol or above max
    leverage. Daily loss cap / first-win stop on the UTC day of realized P&L."""
    skips: dict[str, int] = defaultdict(int)
    trades: list[Trade] = []
    equity = sod = start
    day = -1
    day_pnl = 0.0
    day_trades = 0
    day_won = False
    busy_until = -1
    pending: tuple[int, float] | None = None

    def apply_pending(upto: int | None) -> None:
        nonlocal pending, equity, sod, day, day_pnl, day_won
        if pending is None:
            return
        t_exit, pnl = pending
        if upto is not None and t_exit > upto:
            return
        d = utc_day(t_exit)
        if d != day:
            day, sod, day_pnl, day_won = d, equity, 0.0, False
        equity += pnl
        day_pnl += pnl
        if pnl > 0:
            day_won = True
        pending = None

    for c in sorted(cands, key=lambda x: (x.t_entry, x.sym)):
        apply_pending(c.t_entry)
        if max_concurrent_one and c.t_entry < busy_until:
            skips["CONCURRENCY"] += 1
            continue
        apply_pending(None)
        d = utc_day(c.t_entry)
        if d != day:
            day, sod, day_pnl, day_won, day_trades = d, equity, 0.0, False, 0
        if daily_loss_pct is not None and day_pnl <= -daily_loss_pct * sod:
            skips["LOSS_CAP"] += 1
            continue
        if first_win_stop and day_won:
            skips["FIRST_WIN"] += 1
            continue
        if max_trades_per_day is not None and day_trades >= max_trades_per_day:
            skips["MAX_DAY"] += 1
            continue
        sp = specs[c.sym]
        per_unit = abs(c.entry - c.sl) + c.entry * sp.taker + c.sl * sp.taker
        if per_unit <= 0 or equity <= 0:
            skips["INVALID"] += 1
            continue
        risk_usd = sod * risk_pct * c.risk_factor
        qty = risk_usd / per_unit
        contracts = math.floor(qty / sp.size / sp.vol_unit + 1e-9) * sp.vol_unit
        if contracts < sp.min_vol:
            skips["MIN_SIZE"] += 1
            continue
        qty = contracts * sp.size
        if qty * c.entry / equity > max_leverage:
            skips["LEVERAGE"] += 1
            continue
        fee = {"maker": sp.maker, "taker": sp.taker}
        gross = sum(f * qty * c.side * (px - c.entry) for f, px, _ in c.legs)
        fees = qty * c.entry * fee[c.entry_kind] + sum(f * qty * px * fee[k] for f, px, k in c.legs)
        pnl = gross - fees
        pending = (c.t_exit, pnl)
        busy_until = c.t_exit
        day_trades += 1
        trades.append(Trade(c, pnl, fees, risk_usd, 0.0))
    apply_pending(None)
    eq = start
    for tr in sorted(trades, key=lambda x: x.cand.t_exit):
        eq += tr.pnl
        tr.equity_after = eq
    return trades, dict(skips)


# ------------------------------------------------------------------ statistics


def stats_line(trades: Sequence[Trade], start: float = 300.0) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {"n": 0, "win": 0.0, "net": 0.0, "pf": 0.0, "avg_r": 0.0, "fees": 0.0, "dd": 0.0}
    wins = [t.pnl for t in trades if t.pnl > 0]
    losses = [-t.pnl for t in trades if t.pnl < 0]
    pf = sum(wins) / sum(losses) if losses else math.inf
    eq = peak = start
    dd = 0.0
    for t in sorted(trades, key=lambda x: x.cand.t_exit):
        eq += t.pnl
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {
        "n": n,
        "win": len(wins) / n,
        "net": sum(t.pnl for t in trades),
        "pf": pf,
        "avg_r": statistics.fmean(t.r for t in trades),
        "fees": sum(t.fees for t in trades),
        "dd": dd,
    }


def unit_stats(cands: Sequence[Cand], specs: dict[str, ContractSpec]) -> dict[str, Any]:
    """Independent per-trade statistics in R (every candidate counted, no account limits)."""
    rs = [r_net(c, (specs[c.sym].maker, specs[c.sym].taker)) for c in cands]
    n = len(rs)
    if n == 0:
        return {"n": 0, "win": 0.0, "pf": 0.0, "avg_r": 0.0, "sum_r": 0.0}
    w = [r for r in rs if r > 0]
    lo = [-r for r in rs if r < 0]
    return {
        "n": n,
        "win": len(w) / n,
        "pf": (sum(w) / sum(lo)) if lo else math.inf,
        "avg_r": statistics.fmean(rs),
        "sum_r": sum(rs),
    }


def split_time(t_min: int, t_max: int, frac: float = 0.7) -> int:
    return int(t_min + frac * (t_max - t_min))


def monte_carlo(rs: Sequence[float], runs: int = 1000, seed: int = 7) -> dict[str, float]:
    """Reshuffle trade order (R values, 1R = 1 % of equity): 95th percentile max drawdown (% of
    equity, compounding 1 %/R) and share of runs ending below 50 % of the start (ruin proxy)."""
    if not rs:
        return {"dd95": 0.0, "ruin": 0.0, "end_median": 0.0}
    rng = random.Random(seed)
    dds, ends, ruin = [], [], 0
    base = list(rs)
    for _ in range(runs):
        rng.shuffle(base)
        eq = peak = 1.0
        dd = 0.0
        for r in base:
            eq *= max(0.0, 1 + 0.01 * r)
            peak = max(peak, eq)
            dd = max(dd, 1 - eq / peak)
        dds.append(dd)
        ends.append(eq)
        if eq < 0.5:
            ruin += 1
    dds.sort()
    return {
        "dd95": dds[int(0.95 * runs) - 1] * 100,
        "ruin": ruin / runs * 100,
        "end_median": statistics.median(ends),
    }


# ------------------------------------------------------------------ markdown


def fmt_pf(x: float) -> str:
    return "inf" if math.isinf(x) else f"{x:.2f}"


def md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


def stat_row(label: str, trades: Sequence[Trade], start: float = 300.0) -> list[Any]:
    s = stats_line(trades, start)
    return [
        label,
        s["n"],
        f"{s['win'] * 100:.0f}%",
        f"{s['net']:+.2f}",
        fmt_pf(s["pf"]),
        f"{s['avg_r']:+.2f}",
        f"{s['fees']:.2f}",
        f"{s['dd']:.1f}",
    ]


STAT_HEADERS = ["Config", "Trades", "Win", "Net USDT", "PF", "Avg R", "Fees", "Max DD"]


def utc(t: int) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d %H:%M")


def write_result(name: str, text: str) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    p = RESULTS_DIR / f"{name}.md"
    p.write_text(text, encoding="utf-8")
    return p
