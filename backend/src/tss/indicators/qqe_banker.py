"""nQQE and L3 Banker Fund Flow (ports of the pasted TradingView v4 script; OFFLINE research only).

Closed bars only. NaN until warm-up as in Pine (nz() where the script uses it).
"""

from __future__ import annotations

from collections.abc import Sequence

from tss.indicators import primitives as pr

NAN = pr.NAN


def qqe(
    close: Sequence[float], length: int = 14, smooth: int = 5
) -> tuple[list[float], list[float]]:
    """nQQE fast (QQEF) and slow (QQES) lines. ATR of RSI is the double Wilder smoothing used by
    the script; QQES is the trailing-stop recursion with nz(prev) = 0 at the start."""
    qqef = pr.ema(pr.rsi(close, length), smooth)
    a = 1.0 / length
    wwma = atrrsi = 0.0
    qqes: list[float] = []
    prev_s = 0.0
    for i, f in enumerate(qqef):
        if pr.isnan(f):
            qqes.append(NAN)
            continue
        tr = abs(f - qqef[i - 1]) if i > 0 and not pr.isnan(qqef[i - 1]) else 0.0
        wwma = a * tr + (1 - a) * wwma
        atrrsi = a * wwma + (1 - a) * atrrsi
        qup, qdn = f + atrrsi * 4.236, f - atrrsi * 4.236
        pf = qqef[i - 1] if i > 0 else NAN
        if qup < prev_s:
            cur = qup
        elif (f > prev_s and not pr.isnan(pf) and pf < prev_s) or qdn > prev_s:
            cur = qdn
        elif f < prev_s and not pr.isnan(pf) and pf > prev_s:
            cur = qup
        else:
            cur = prev_s
        qqes.append(cur)
        prev_s = cur
    return qqef, qqes


def xsa(src: Sequence[float], length: int, wei: float) -> list[float]:
    """The script's xsa(): rolling sum / length, then a weighted recursive average."""
    out = [NAN] * len(src)
    sumf = 0.0
    prev = NAN
    for i, x in enumerate(src):
        back = src[i - length] if i >= length else NAN
        sumf = sumf - pr.nz(back) + pr.nz(x)
        ma = NAN if pr.isnan(back) else sumf / length
        cur = ma if pr.isnan(prev) else (pr.nz(x) * wei + prev * (length - wei)) / length
        out[i] = cur
        prev = cur
    return out


def banker(
    open_: Sequence[float],
    high: Sequence[float],
    low: Sequence[float],
    close: Sequence[float],
) -> tuple[list[float], list[float]]:
    """(fundtrend, bullbearline) of the L3 Banker Fund Flow script."""
    hh, ll = pr.highest(high, 27), pr.lowest(low, 27)
    raw = [
        NAN if pr.isnan(h) or h == lo else (c - lo) / (h - lo) * 100
        for c, h, lo in zip(close, hh, ll, strict=True)
    ]
    x1 = xsa(raw, 5, 1)
    x2 = xsa(x1, 3, 1)
    fund = [
        NAN if pr.isnan(a) or pr.isnan(b) else ((3 * a - 2 * b - 50) * 1.032 + 50)
        for a, b in zip(x1, x2, strict=True)
    ]
    typ = [(2 * c + h + lo + o) / 5 for o, h, lo, c in zip(open_, high, low, close, strict=True)]
    lol, hoh = pr.lowest(low, 34), pr.highest(high, 34)
    ratio = [
        NAN if pr.isnan(a) or pr.isnan(b) or a == b else (t - a) / (b - a) * 100
        for t, a, b in zip(typ, lol, hoh, strict=True)
    ]
    return fund, pr.ema(ratio, 13)
