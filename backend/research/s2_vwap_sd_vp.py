"""Strategy 2 backtest: session VWAP 2.618 sigma fade + daily ATR levels + volume profile.

Spec: agent-kit/reference/STRATEGY_VWAP_SD_VOLUME_PROFILE.md (v1.2). ANALYSIS ONLY.

  uv run python research/s2_vwap_sd_vp.py --db-host <tss-db-1 ip>

Data: archive 1m (88 symbols, 2026-10-23 .. 11-25) -> 5m built from 1m; 1h -> daily bars
(PDC + ATR14 daily); 15m -> movers pool + ADX trend guard. The OI gate cannot be backtested (no
OI history): oi_factor = 1.0, OI_NA is not applied (the spec's own backtest mode). Buy/sell split
= CLV approximation of the kline. Setups do not depend on the volume result, so every trigger is
recorded with its volume ratios and the side_mult sweep is applied afterwards (VP_FAIL setups are
shadow-logged as the spec asks). Pool mode is applied per candidate at the trigger bar.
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
NAN = math.nan
LVL_MULTS = (0.236, 0.382, 0.618, 1.0, 1.236, 1.618)
BAND_K = 2.618
SLIP = 1
WARM_BARS = 12
LVL_TOL = 0.25
TRIG_WINDOW = 6
SL_BUF = 0.25
VP_BIN_PCT = 0.001
VP_MIN_BINS = 20
MAX_ATTEMPTS = 2


def session_stats(b5: C.Bars) -> tuple[list[float], list[float]]:
    """VWAP and sigma (volume weighted) of hlc3 since 00:00 UTC, including the current bar."""
    n = len(b5)
    vw = [NAN] * n
    sg = [NAN] * n
    day = -1
    s_pv = s_p2v = s_v = 0.0
    for i in range(n):
        d = b5.t[i] // 86400
        if d != day:
            day, s_pv, s_p2v, s_v = d, 0.0, 0.0, 0.0
        tp = (b5.h[i] + b5.l[i] + b5.c[i]) / 3.0
        s_pv += tp * b5.v[i]
        s_p2v += tp * tp * b5.v[i]
        s_v += b5.v[i]
        if s_v > 0:
            m = s_pv / s_v
            vw[i] = m
            sg[i] = math.sqrt(max(0.0, s_p2v / s_v - m * m))
    return vw, sg


def daily_levels(b1h: C.Bars) -> dict[int, tuple[float, float]]:
    """UTC day start -> (previous daily close, ATR14 of the daily bars ending the previous day)."""
    d = C.resample_complete(b1h, 3600, 86400)
    atr = P.atr(d.h, d.l, d.c, 14)
    out = {}
    for i in range(15, len(d)):
        if d.t[i] - d.t[i - 1] == 86400 and atr[i - 1] == atr[i - 1]:
            out[d.t[i]] = (d.c[i - 1], atr[i - 1])
    return out


def vp_ratio(
    b1: C.Bars, i1_lo: int, i1_hi: int, ext: float, side: int, tick: float
) -> tuple[float, int]:
    """(zone mean side volume / session mean side volume, non-empty bins) for 1m bars
    [i1_lo, i1_hi) of the session. side +1 uses buy volume (long fade), -1 sell volume."""
    open_px = b1.o[i1_lo]
    bin_h = max(tick, VP_BIN_PCT * open_px)
    vol: dict[int, float] = {}
    for k in range(i1_lo, i1_hi):
        lo_b = math.floor(b1.l[k] / bin_h)
        hi_b = math.floor(b1.h[k] / bin_h)
        rng = b1.h[k] - b1.l[k]
        buy_share = 0.5 if rng <= 0 else (b1.c[k] - b1.l[k]) / rng
        share = buy_share if side == 1 else 1.0 - buy_share
        part = b1.v[k] * share / (hi_b - lo_b + 1)
        for bb in range(lo_b, hi_b + 1):
            vol[bb] = vol.get(bb, 0.0) + part
    nonempty = [v for v in vol.values() if v > 0]
    if len(nonempty) < VP_MIN_BINS:
        return NAN, len(nonempty)
    mean_all = sum(nonempty) / len(nonempty)
    eb = math.floor(ext / bin_h)
    zone = sum(vol.get(bb, 0.0) for bb in range(eb - 2, eb + 3)) / 5.0
    return (zone / mean_all if mean_all > 0 else NAN), len(nonempty)


def adx_at(adx15, pdi15, mdi15, t15, T):
    k = bisect_right(t15, T - 900) - 1  # last 15m bar closed at or before T
    if k < 0:
        return NAN, NAN, NAN
    return adx15[k], pdi15[k], mdi15[k]


def exit_sim(sym, b5, atr5, j, side, entry, sl, tp1, tp2, tick, maker, taker, trail_atr, tag):
    """Manage from 5m bar j (entry bar open). 50 % at TP1, then BE + chandelier trail, TP2 caps."""
    init_sl = sl
    be = 2 * taker * entry + tick
    stage = 0
    hh = -math.inf if side == 1 else math.inf
    legs: list[tuple[float, float, str]] = []
    n = len(b5)
    for k in range(j, n):
        o, h, lo = b5.o[k], b5.h[k], b5.l[k]
        hit_sl = lo <= sl if side == 1 else h >= sl
        if hit_sl:
            px = (min(sl, o) if side == 1 else max(sl, o)) - side * SLIP * tick
            rest = 1.0 - sum(f for f, _, _ in legs)
            legs.append((rest, px, "taker"))
            reason = "SL" if stage == 0 else "TRAIL"
            return C.Cand(
                sym, side, b5.t[j], b5.t[k] + 300, entry, init_sl, legs, "taker", reason, tag=tag
            )
        if stage == 0 and ((h >= tp1) if side == 1 else (lo <= tp1)):
            legs.append((0.5, tp1, "maker"))
            stage = 1
            sl = entry + side * be
            hh = h if side == 1 else lo
        if stage == 1 and ((h >= tp2) if side == 1 else (lo <= tp2)):
            legs.append((0.5, tp2, "maker"))
            return C.Cand(
                sym, side, b5.t[j], b5.t[k] + 300, entry, init_sl, legs, "taker", "TP2", tag=tag
            )
        if stage == 1:
            if side == 1:
                hh = max(hh, h)
                sl = max(sl, hh - trail_atr * atr5[k])
            else:
                hh = min(hh, lo)
                sl = min(sl, hh + trail_atr * atr5[k])
    return None


def run_symbol(sym: str):
    b1, b15, b1h = DATA["b1"][sym], DATA["b15"][sym], DATA["b1h"][sym]
    sp = DATA["specs"][sym]
    b5 = C.resample_complete(b1, 60, 300)
    if len(b5) < 600 or len(b15) < 200:
        return sym, [], {}
    lv = daily_levels(b1h)
    vw, sg = session_stats(b5)
    atr5 = P.atr(b5.h, b5.l, b5.c, 14)
    pdi, mdi, adx = C.adx_dmi(b15.h, b15.l, b15.c, 14)
    t1 = b1.t
    gate_pool, rank_pool = DATA["pool_gate"], DATA["pool_rank"]
    tick, maker, taker = sp.tick, sp.maker, sp.taker
    cands: list = []
    stats: dict[str, int] = {}

    def bump(k: str) -> None:
        stats[k] = stats.get(k, 0) + 1

    for rev in DATA["rev_list"]:
        for conf in (True, False):
            for side in (1, -1):
                state = 0  # 0 idle, 1 touched
                ext = NAN
                ext_i = -1
                day = -1
                attempts = 0
                for i in range(30, len(b5) - 1):
                    t = b5.t[i]
                    d = t // 86400 * 86400
                    if d != day:
                        day, attempts, state = d, 0, 0
                    if (t - d) // 300 < WARM_BARS or d not in lv or vw[i] != vw[i] or sg[i] <= 0:
                        continue
                    pdc, atr_d = lv[d]
                    h, lo, c = b5.h[i], b5.l[i], b5.c[i]
                    a = atr5[i]
                    if a != a:
                        continue
                    band = vw[i] - side * BAND_K * sg[i]
                    touched = lo <= band if side == 1 else h >= band
                    if state == 0:
                        if not touched:
                            continue
                        state, ext, ext_i = 1, (lo if side == 1 else h), i
                    else:
                        if (side == 1 and lo < ext) or (side == -1 and h > ext):
                            ext, ext_i = (lo if side == 1 else h), i
                    # reset rules
                    inside = c > vw[i] - sg[i] if side == 1 else c < vw[i] + sg[i]
                    # confluence with a daily ATR level
                    lvl_m = None
                    if conf:
                        for m_ in LVL_MULTS:
                            lvl = pdc - side * m_ * atr_d
                            if abs(ext - lvl) <= LVL_TOL * a:
                                lvl_m = m_
                                break
                        armed = lvl_m is not None
                    else:
                        armed, lvl_m = True, 0.0
                    trig = (
                        armed
                        and i - ext_i <= TRIG_WINDOW
                        and (c >= ext + rev * a if side == 1 else c <= ext - rev * a)
                    )
                    if not trig:
                        if i - ext_i > TRIG_WINDOW or inside:
                            state = 0
                        continue
                    state = 0
                    attempts += 1
                    if attempts > MAX_ATTEMPTS:
                        bump("MAX_ATTEMPTS")
                        continue
                    T = t + 300
                    # volume profile with 1m bars closed up to the trigger bar
                    lo1 = _lb(t1, d)
                    hi1 = _lb(t1, T)
                    ratio, nb = (
                        vp_ratio(b1, lo1, hi1, ext, side, tick) if hi1 - lo1 > 30 else (NAN, 0)
                    )
                    vw_t, sg_t = vw[i], sg[i]
                    tp1 = vw_t - side * sg_t
                    tp2 = vw_t
                    j = i + 1
                    entry = b5.o[j] + side * SLIP * tick
                    sl = ext - side * (SL_BUF * a + tick)
                    if (entry - tp1) * side >= 0:
                        bump("NO_ROOM")
                        continue
                    if (entry - sl) * side <= 0:
                        bump("INVALID")
                        continue
                    gain = (tp1 - entry) * side - (entry * taker + tp1 * maker)
                    loss = (entry - sl) * side + (entry * taker + sl * taker)
                    if loss <= 0 or gain / loss < 1.0:
                        bump("LOW_RR")
                        continue
                    ad, pdv, mdv = adx_at(adx, pdi, mdi, b15.t, T)
                    against = ad >= 30 and ((mdv > pdv) if side == 1 else (pdv > mdv))
                    tag = {
                        "rev": rev,
                        "conf": conf,
                        "ratio": ratio,
                        "bins": nb,
                        "lvl": lvl_m,
                        "guard": bool(against),
                        "hour": (t // 3600) % 24,
                        "side": side,
                        "gate": C.pool_ok(gate_pool, sym, T),
                        "rank": C.pool_ok(rank_pool, sym, T),
                        "attempt": attempts,
                        "T": T,
                    }
                    for trail in DATA["trail_list"]:
                        c_ = exit_sim(
                            sym,
                            b5,
                            atr5,
                            j,
                            side,
                            entry,
                            sl,
                            tp1,
                            tp2,
                            tick,
                            maker,
                            taker,
                            trail,
                            dict(tag, trail=trail),
                        )
                        if c_:
                            cands.append(c_)
    return sym, cands, stats


def _lb(arr, x):
    from bisect import bisect_left

    return bisect_left(arr, x)


def sel(cands, rev=0.5, conf=True, trail=1.0, sm=1.5, guard=False, pool="gate", vp=True):
    out = []
    for c in cands:
        g = c.tag
        if g["rev"] != rev or g["conf"] != conf or g["trail"] != trail:
            continue
        if pool == "gate" and not g["gate"]:
            continue
        if pool == "rank" and not g["rank"]:
            continue
        if guard and g["guard"]:
            continue
        r = g["ratio"]
        passed = r == r and r >= sm
        if vp and not passed:
            continue
        out.append(c)
    return out


async def amain(args) -> None:
    b1 = await C.load_interval(args.db_host, "1m")
    b15 = await C.load_interval(args.db_host, "15m")
    b1h = await C.load_interval(args.db_host, "1h")
    specs, denied = await C.load_universe()
    names = C.eligible(b1.keys(), specs, denied)
    print(f"symbols: {len(names)} of {len(b1)} with 1m data", file=sys.stderr)
    t0 = min(b1[n].t[0] for n in names)
    t1 = max(b1[n].t[-1] for n in names) + 60
    pool_gate = C.build_pool(b15, 50, gates=True)
    pool_rank = C.build_pool(b15, 50, gates=False)
    DATA.update(
        b1=b1,
        b15=b15,
        b1h=b1h,
        specs=specs,
        pool_gate=pool_gate,
        pool_rank=pool_rank,
        rev_list=(0.3, 0.5, 0.75),
        trail_list=(0.75, 1.0, 1.5),
    )
    with mp.get_context("fork").Pool(4) as p:
        res = p.map(run_symbol, names, chunksize=2)
    cands = [c for _, lst, _ in res for c in lst]
    skips: dict[str, int] = {}
    for _, _, st in res:
        for k, v in st.items():
            skips[k] = skips.get(k, 0) + v
    ts = C.split_time(t0, t1)
    print(f"candidates: {len(cands)}", file=sys.stderr)

    def run(label, lst):
        tr, sk = C.portfolio(lst, specs, risk_pct=0.01, daily_loss_pct=0.03)
        return tr, C.stat_row(label, tr)

    rows = []
    base = sel(cands)
    tr_base, r = run(
        "**Spec baseline** (rev 0.5, ATR-level confluence, trail 1.0, side_mult 1.5, gate pool)",
        base,
    )
    rows.append(r)
    ibs = [x for x in tr_base if x.cand.t_entry < ts]
    oos = [x for x in tr_base if x.cand.t_entry >= ts]
    rows += [C.stat_row("  baseline in-sample", ibs), C.stat_row("  baseline out-of-sample", oos)]
    for pool in ("rank", "none"):
        rows.append(run(f"pool = {pool}", sel(cands, pool=pool))[1])
    for sm in (1.0, 0.5, 0.25, 0.1):
        t_, r_ = run(f"side_mult {sm} (data-driven; spec is 1.5)", sel(cands, sm=sm))
        rows.append(r_)
        rows.append(C.stat_row("   in-sample", [x for x in t_ if x.cand.t_entry < ts]))
        rows.append(C.stat_row("   out-of-sample", [x for x in t_ if x.cand.t_entry >= ts]))
    t_off, r_off = run("volume profile filter OFF (gate pool)", sel(cands, vp=False))
    rows.append(r_off)
    rows.append(C.stat_row("   in-sample", [x for x in t_off if x.cand.t_entry < ts]))
    rows.append(C.stat_row("   out-of-sample", [x for x in t_off if x.cand.t_entry >= ts]))
    # concentration of the VP-off result
    by_sym: dict = {}
    by_day: dict = {}
    for x in t_off:
        by_sym[x.cand.sym] = by_sym.get(x.cand.sym, 0.0) + x.pnl
        dkey = C.utc(x.cand.t_entry)[:10]
        by_day[dkey] = by_day.get(dkey, 0.0) + x.pnl
    top_s = sorted(by_sym.items(), key=lambda kv: -kv[1])[:3]
    top_d = sorted(by_day.items(), key=lambda kv: -kv[1])[:3]
    best_s = top_s[0][0] if top_s else None
    best_d = top_d[0][0] if top_d else None
    ex_s = [x for x in t_off if x.cand.sym != best_s]
    ex_d = [x for x in t_off if C.utc(x.cand.t_entry)[:10] != best_d]
    conc = (
        f"VP-off concentration: top symbols {[(a, round(b, 1)) for a, b in top_s]}, top days "
        f"{[(a, round(b, 1)) for a, b in top_d]}; ex-best-symbol {C.stat_row('x', ex_s)[1:6]}, "
        f"ex-best-day {C.stat_row('x', ex_d)[1:6]}"
    )
    rows.append(C.stat_row(f"   ex-best-symbol ({best_s})", ex_s))
    rows.append(C.stat_row(f"   ex-best-day ({best_d})", ex_d))
    # the spec volume filter passes nothing, so the other variants are measured with it OFF
    for rv in (0.3, 0.75):
        rows.append(run(f"[VP off] rev_atr {rv}", sel(cands, rev=rv, vp=False))[1])
    for tr_ in (0.75, 1.5):
        rows.append(run(f"[VP off] trail_atr {tr_}", sel(cands, trail=tr_, vp=False))[1])
    rows.append(run("[VP off] trend_guard ON", sel(cands, guard=True, vp=False))[1])
    rows.append(run("[VP off] pool = rank", sel(cands, pool="rank", vp=False))[1])
    rows.append(run("[VP off] pool = none", sel(cands, pool="none", vp=False))[1])
    rows.append(
        run("[VP off] NO ATR-level confluence, gate pool", sel(cands, conf=False, vp=False))[1]
    )
    rows.append(
        run("[VP off] NO confluence, pool none", sel(cands, conf=False, vp=False, pool="none"))[1]
    )

    def ustat(lst):
        u = C.unit_stats(lst, specs)
        return [
            u["n"],
            f"{u['win'] * 100:.0f}%",
            C.fmt_pf(u["pf"]),
            f"{u['avg_r']:+.3f}",
            f"{u['sum_r']:+.1f}",
        ]

    vp_all = sel(cands, vp=False)
    vp_pass = sel(cands, vp=True)
    by_lvl: dict = {}
    for c in vp_all:
        by_lvl.setdefault(c.tag["lvl"], []).append(c)
    by_hr: dict = {}
    for c in vp_all:
        by_hr.setdefault(c.tag["hour"] // 4 * 4, []).append(c)
    by_side = {
        1: [c for c in vp_all if c.tag["side"] == 1],
        -1: [c for c in vp_all if c.tag["side"] == -1],
    }
    rat = sorted(
        c.tag["ratio"]
        for c in sel(cands, vp=False, pool="none")
        if c.tag["ratio"] == c.tag["ratio"]
    )
    nan_n = sum(1 for c in sel(cands, vp=False, pool="none") if c.tag["ratio"] != c.tag["ratio"])
    bins_ = sorted(c.tag["bins"] for c in sel(cands, vp=False, pool="none"))
    q = lambda a, f: a[int(f * (len(a) - 1))] if a else float("nan")  # noqa: E731
    diag = (
        f"Volume-ratio diagnostics (all setups, pool none): n={len(rat) + nan_n}, ratio NaN (fewer than {VP_MIN_BINS} "
        f"non-empty bins or too few 1m bars)={nan_n}; ratio quantiles p10/p50/p90/max = "
        f"{q(rat, 0.1):.2f}/{q(rat, 0.5):.2f}/{q(rat, 0.9):.2f}/{(rat[-1] if rat else float('nan')):.2f}; "
        f"non-empty bins p10/p50/p90 = {q(bins_, 0.1)}/{q(bins_, 0.5)}/{q(bins_, 0.9)}"
    )
    print(diag, file=sys.stderr)
    mix: dict = {}
    for x in t_off:
        mix.setdefault(x.cand.exit_reason, []).append(x.pnl)
    lines = [
        "# Strategy 2: VWAP 2.618 sigma + ATR levels + volume profile (spec STRATEGY_VWAP_SD_VOLUME_PROFILE.md v1.2)",
        "",
        f"Data: archive 1m (5m built from 1m), 1h (daily levels), 15m (pool, ADX), {C.utc(t0)} to {C.utc(t1)} UTC, "
        f"{len(names)} symbols with 1m data (denylist + tradfi zones + BTC/ETH/BNB removed). Only about 33 days exist at "
        f"1m, so samples are small. 300 USDT, risk 1 %, loss cap 3 %, one position, per-symbol fees, 1 tick slippage. "
        f"OI gate OFF (no OI history), buy/sell = CLV approximation. IS = first 70 % (to {C.utc(ts)}).",
        "",
        f"Setup funnel skips (all variants summed): {skips}",
        "",
        diag,
        "",
        "## Account simulation (baseline and one-at-a-time variants)",
        "",
        C.md_table(C.STAT_HEADERS, rows),
        "",
        conc,
        "",
        "## Per-trade R view (volume filter OFF, gate pool, ATR confluence; no account limits)",
        "",
        C.md_table(
            ["Group", "Signals", "Win", "PF", "Avg R", "Sum R"],
            [
                ["VP pass (ratio >= 1.5), gate pool"] + ustat(base),
                ["VP all (no volume filter), gate pool"] + ustat(vp_all),
                ["VP fail only (shadow), gate pool"]
                + ustat([c for c in vp_all if c not in vp_pass]),
            ]
            + [
                [f"ATR level {k}"] + ustat(v)
                for k, v in sorted(by_lvl.items(), key=lambda kv: (kv[0] is None, kv[0]))
            ]
            + [[f"UTC hour {k:02d}-{k + 3:02d}"] + ustat(v) for k, v in sorted(by_hr.items())]
            + [["longs"] + ustat(by_side[1]), ["shorts"] + ustat(by_side[-1])],
        ),
        "",
        "Exit mix, volume filter OFF variant:",
        "",
        C.md_table(
            ["Exit", "Trades", "Net USDT"],
            [[k, len(v), f"{sum(v):+.2f}"] for k, v in sorted(mix.items())],
        ),
        "",
        f"Monte Carlo (VP-off variant R, 1000 reshuffles): {C.monte_carlo([x.r for x in t_off])}",
        "",
        "## Verdict",
        "",
        "(pending)",
        "",
    ]
    p = C.write_result("s2_vwap_sd_vp", "\n".join(lines))
    print(p)
    print("\n".join(lines[:45]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    asyncio.run(amain(ap.parse_args()))
