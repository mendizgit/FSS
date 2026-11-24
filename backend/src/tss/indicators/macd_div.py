"""MACD triple-divergence helpers (spec STRATEGY_MACD_TRIPLE_DIVERGENCE §2-§4). Pure functions.

Closed bars only. Pivots are reported with the bar that confirms them (centre + right).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from tss.indicators import primitives as p


def macd(
    close: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[p.Series, p.Series, p.Series]:
    """EMA-based MACD: (line, signal, hist) with hist = line - signal."""
    f, s = p.ema(close, fast), p.ema(close, slow)
    line = [a - b if not (p.isnan(a) or p.isnan(b)) else p.NAN for a, b in zip(f, s, strict=True)]
    sig = p.ema(line, signal)
    hist = [
        a - b if not (p.isnan(a) or p.isnan(b)) else p.NAN for a, b in zip(line, sig, strict=True)
    ]
    return line, sig, hist


@dataclass(frozen=True)
class Pivot:
    centre: int  # bar index of the extreme
    confirm: int  # bar index at which it became known (centre + right)
    price: float


def pivots(values: Sequence[float], left: int, right: int, high: bool) -> list[Pivot]:
    """Confirmed pivot highs (high=True) or lows, oldest first."""
    raw = p.pivot_high(values, left, right) if high else p.pivot_low(values, left, right)
    return [Pivot(i - right, i, v) for i, v in enumerate(raw) if not p.isnan(v)]


def merge_levels(levels: Sequence[float], tol: float) -> list[float]:
    """Merge levels closer than `tol` (cluster mean)."""
    out: list[list[float]] = []
    for lv in sorted(levels):
        if out and lv - out[-1][-1] < tol:
            out[-1].append(lv)
        else:
            out.append([lv])
    return [sum(c) / len(c) for c in out]


def at_level(
    levels: Sequence[float], extreme: float, bar_low: float, bar_high: float, tol: float
) -> bool:
    """X is 'at a level' when within `tol` of it or the X bar's range pierced it (§3.3)."""
    return any(abs(extreme - lv) <= tol or bar_low <= lv <= bar_high for lv in levels)
