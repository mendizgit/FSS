"""Strategy 5 backtest: opening-window EMA9 / session-VWAP cross + ADX filter + ATR 3R exits.

Spec: agent-kit/reference/Trend-Momentum Strategy.md (a prompt template with blanks). Blanks filled
with the user's instructions (2026-11-25) and the current TSS test setup:
  instrument  = top-50 by 24h turnover at the signal bar (movers gates not applied), denylist +
                tradfi zones removed, BTC/ETH/BNB kept (spec does not exclude them)
  timeframe   = 5m (archive 2026-08-02 .. 2026-11-05)
  sessions    = three "session opens" instead of RTH: 00:00 UTC, Asia open 09:00 HKT (= 01:00 UTC),
                US open 09:30 New York (DST aware). Entry window = first 60 min, VWAP anchored to the
                session open, flatten 6h25m after the open (RTH 09:30-15:55 analogue)
  costs       = per-symbol MEXC fees, 1 tick slippage on market/stop/flatten fills
  account     = 300 USDT, 1 % risk per 1.5 ATR stop, loss cap 3 %, one position at a time
Rules as in the spec: EMA9 crosses VWAP, ADX >= threshold (sweep 0,18,26,30,34,36,38), optional
DI confirmation, entry next bar open, SL 1.5 ATR, TP 4.5 ATR (3R), SL first when both in a bar,
max one trade per symbol per session. ANALYSIS ONLY.

  uv run python research/s5_trend_momentum.py --db-host <tss-db-1 ip>
"""

from __future__ import annotations

import argparse
import asyncio
import multiprocessing as mp
import sys
from bisect import bisect_left
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import common as C
from tss.indicators import primitives as P

NY = ZoneInfo("America/New_York")
DATA: dict = {}
WINDOW = 3600
FLAT_AFTER = 6 * 3600 + 25 * 60
THRS = (0, 18, 26, 30, 34, 36, 38)
SESSIONS = ("UTC00", "ASIA", "US")


def open_ts(sess: str, d: date) -> int:
    if sess == "UTC00":
        return int(datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp())
    if sess == "ASIA":
        return int(datetime(d.year, d.month, d.day, 1, tzinfo=UTC).timestamp())
    return int(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).astimezone(UTC).timestamp())


def run_symbol(sym: str):
    b = DATA["b5"][sym]
    sp = DATA["specs"][sym]
    pool = DATA["pool"]
    if len(b) < 2000:
        return sym, []
    ema = P.ema(b.c, 9)
    atr = P.atr(b.h, b.l, b.c, 14)
    pdi, mdi, adx = C.adx_dmi(b.h, b.l, b.c, 14)
    tick = sp.tick
    n = len(b)
    out = []
    first_d = datetime.fromtimestamp(b.t[0], UTC).date() + timedelta(days=1)
    last_d = datetime.fromtimestamp(b.t[-1], UTC).date() - timedelta(days=1)
    d = first_d
    while d <= last_d:
        day = d
        d += timedelta(days=1)
        for sess in SESSIONS:
            t0 = open_ts(sess, day)
            i0 = bisect_left(b.t, t0)
            if i0 >= n - 80 or b.t[i0] != t0:
                continue
            # session VWAP over bars from the open
            pv = vol = 0.0
            vwap_prev = None
            ema_prev = None
            end_i = bisect_left(b.t, t0 + WINDOW)
            events = []
            for i in range(i0, end_i):
                tp = (b.h[i] + b.l[i] + b.c[i]) / 3.0
                pv += tp * b.v[i]
                vol += b.v[i]
                vw = pv / vol if vol > 0 else None
                if (
                    vw is not None
                    and vwap_prev is not None
                    and ema[i] == ema[i]
                    and ema_prev == ema_prev
                ):
                    side = 0
                    if ema_prev <= vwap_prev and ema[i] > vw:
                        side = 1
                    elif ema_prev >= vwap_prev and ema[i] < vw:
                        side = -1
                    if side and atr[i] == atr[i] and adx[i] == adx[i]:
                        events.append((i, side))
                vwap_prev, ema_prev = vw, ema[i]
            t_flat = t0 + FLAT_AFTER
            for i, side in events:
                T = b.t[i] + 300
                a = atr[i]
                j = i + 1
                if j >= n or a <= 0:
                    continue
                entry = b.o[j] + side * tick
                sl = entry - side * 1.5 * a
                tp = entry + side * 4.5 * a
                cand = None
                for k in range(j, n):
                    if b.t[k] >= t_flat:
                        px = b.o[k] - side * tick
                        cand = C.Cand(
                            sym,
                            side,
                            b.t[j],
                            b.t[k],
                            entry,
                            sl,
                            [(1.0, px, "taker")],
                            "taker",
                            "FLAT",
                        )
                        break
                    o, h, lo = b.o[k], b.h[k], b.l[k]
                    if (side == 1 and lo <= sl) or (side == -1 and h >= sl):
                        px = (min(sl, o) if side == 1 else max(sl, o)) - side * tick
                        cand = C.Cand(
                            sym,
                            side,
                            b.t[j],
                            b.t[k] + 300,
                            entry,
                            sl,
                            [(1.0, px, "taker")],
                            "taker",
                            "SL",
                        )
                        break
                    if (side == 1 and h >= tp) or (side == -1 and lo <= tp):
                        cand = C.Cand(
                            sym,
                            side,
                            b.t[j],
                            b.t[k] + 300,
                            entry,
                            sl,
                            [(1.0, tp, "maker")],
                            "taker",
                            "TP",
                        )
                        break
                if cand is None:
                    continue
                cand.tag = {
                    "sess": sess,
                    "key": (sym, sess, day),
                    "adx": adx[i],
                    "di_ok": (pdi[i] > mdi[i]) if side == 1 else (mdi[i] > pdi[i]),
                    "rank": C.pool_ok(pool, sym, T),
                    "t_sig": T,
                }
                out.append(cand)
    return sym, out


def select(events, thr, di, sessions, rank=True):
    """First qualifying event per (symbol, session, day)."""
    chosen = {}
    for c in sorted(events, key=lambda x: x.t_entry):
        g = c.tag
        if g["sess"] not in sessions:
            continue
        if rank and not g["rank"]:
            continue
        if g["adx"] < thr or (di and not g["di_ok"]):
            continue
        chosen.setdefault(g["key"], c)
    return list(chosen.values())


async def amain(args) -> None:
    b5 = await C.load_interval(args.db_host, "5m")
    b15 = await C.load_interval(args.db_host, "15m")
    specs, denied = await C.load_universe()
    names = C.eligible(b5.keys(), specs, denied, exclude_majors=False)
    print(f"symbols: {len(names)}", file=sys.stderr)
    t0 = min(b5[n].t[0] for n in names)
    t1 = max(b5[n].t[-1] for n in names) + 300
    pool = C.build_pool(b15, 50, gates=False)
    DATA.update(b5=b5, specs=specs, pool=pool)
    with mp.get_context("fork").Pool(4) as p:
        res = p.map(run_symbol, names, chunksize=2)
    events = [c for _, lst in res for c in lst]
    print(f"events with an exit: {len(events)}", file=sys.stderr)
    ts = C.split_time(t0, t1)

    def u(lst):
        x = C.unit_stats(lst, specs)
        return x

    def row_u(lab, lst):
        x = u(lst)
        return [
            lab,
            x["n"],
            f"{x['win'] * 100:.0f}%",
            C.fmt_pf(x["pf"]),
            f"{x['avg_r']:+.3f}",
            f"{x['sum_r']:+.1f}",
        ]

    sweep, acct = [], []
    for thr in THRS:
        lst = select(events, thr, False, SESSIONS)
        a = [c for c in lst if c.t_entry < ts]
        b_ = [c for c in lst if c.t_entry >= ts]
        xa, xb = u(a), u(b_)
        sweep.append(
            row_u(f"ADX >= {thr}", lst)
            + [f"{C.fmt_pf(xa['pf'])} ({xa['n']})", f"{C.fmt_pf(xb['pf'])} ({xb['n']})"]
        )
        tr, sk = C.portfolio(lst, specs, risk_pct=0.01, daily_loss_pct=0.03)
        acct.append(C.stat_row(f"ADX >= {thr}", tr))
    per_sess = []
    for sess in SESSIONS:
        for thr in (0, 36):
            per_sess.append(row_u(f"{sess} · ADX >= {thr}", select(events, thr, False, (sess,))))
    di_rows = [
        row_u(f"ALL · ADX >= {thr} + DI confirm", select(events, thr, True, SESSIONS))
        for thr in (0, 26, 36)
    ]
    norank = [
        row_u(
            f"ALL · ADX >= {thr} · no pool filter", select(events, thr, False, SESSIONS, rank=False)
        )
        for thr in (0, 36)
    ]
    # walk-forward: train 30 d choose threshold (unit R sum, n>=30), test next 15 d, step 15 d
    day = 86400
    wfo = []
    cur = t0
    chosen_log = []
    while cur + 45 * day <= t1:
        tr_lo, tr_hi, te_hi = cur, cur + 30 * day, cur + 45 * day
        best = None
        for thr in THRS:
            lst = [c for c in select(events, thr, False, SESSIONS) if tr_lo <= c.t_entry < tr_hi]
            x = u(lst)
            if x["n"] >= 30 and (best is None or x["avg_r"] > best[0]):
                best = (x["avg_r"], thr)
        if best:
            test = [
                c for c in select(events, best[1], False, SESSIONS) if tr_hi <= c.t_entry < te_hi
            ]
            wfo += test
            chosen_log.append(
                f"{C.utc(tr_hi)[:10]}: ADX>={best[1]} (train avgR {best[0]:+.3f}, test n={len(test)})"
            )
        cur += 15 * day
    base = select(events, 36, False, SESSIONS)
    tr36, sk36 = C.portfolio(base, specs, risk_pct=0.01, daily_loss_pct=0.03)
    allr = [C.r_net(c, (specs[c.sym].maker, specs[c.sym].taker)) for c in base]
    mix: dict = {}
    for c in base:
        mix.setdefault(c.exit_reason, []).append(
            C.r_net(c, (specs[c.sym].maker, specs[c.sym].taker))
        )
    lines = [
        "# Strategy 5: Trend-Momentum (opening-window EMA9/VWAP cross + ADX + ATR 3R)",
        "",
        "Spec: `agent-kit/reference/Trend-Momentum Strategy.md` (template with blanks). Blanks filled as documented in "
        "`backend/research/s5_trend_momentum.py`: top-50 pool by 24h turnover (denylist applied), 5m, sessions = 00:00 UTC, "
        f"Asia open (09:00 HKT = 01:00 UTC), US open (09:30 New York, DST aware); 60 min entry window; flatten 6h25m after the open. "
        f"Data {C.utc(t0)} to {C.utc(t1)} UTC, {len(names)} symbols, 1 tick slippage, per-symbol fees, SL 1.5 ATR, TP 4.5 ATR, "
        f"one trade per symbol per session. IS = first 70 % (to {C.utc(ts)}).",
        "",
        "## ADX sweep, all three sessions, no DI confirmation (per-trade R, every selected signal counted)",
        "",
        C.md_table(
            ["Config", "Trades", "Win", "PF", "Avg R", "Sum R", "IS PF (n)", "OOS PF (n)"], sweep
        ),
        "",
        "## Same sweep through the account (300 USDT, 1 %, one position, 3 % cap)",
        "",
        C.md_table(C.STAT_HEADERS, acct),
        "",
        "## By session",
        "",
        C.md_table(["Config", "Trades", "Win", "PF", "Avg R", "Sum R"], per_sess),
        "",
        "## DI confirmation and pool filter variants",
        "",
        C.md_table(["Config", "Trades", "Win", "PF", "Avg R", "Sum R"], di_rows + norank),
        "",
        "## Walk-forward (train 30 d picks the ADX threshold by avg R, test next 15 d, step 15 d), stitched OOS",
        "",
        C.md_table(
            ["Config", "Trades", "Win", "PF", "Avg R", "Sum R"], [row_u("stitched OOS", wfo)]
        ),
        "",
        "Thresholds chosen per fold: " + "; ".join(chosen_log),
        "",
        "## ADX >= 36 (spec default) detail",
        "",
        C.md_table(
            ["Exit", "Trades", "Avg R", "Sum R"],
            [
                [k, len(v), f"{sum(v) / len(v):+.3f}", f"{sum(v):+.1f}"]
                for k, v in sorted(mix.items())
            ],
        ),
        "",
        f"Account skips: {sk36}. Monte Carlo (1000 reshuffles of the per-trade R, 1 % risk per R): {C.monte_carlo(allr)}",
        "",
        "## Verdict",
        "",
        "(pending)",
        "",
    ]
    p = C.write_result("s5_trend_momentum", "\n".join(lines))
    print(p)
    print("\n".join(lines[:70]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-host", required=True)
    asyncio.run(amain(ap.parse_args()))
