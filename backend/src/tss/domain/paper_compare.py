"""Summary figures for comparing the live and shadow paper copies over the same period."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class CopyStats:
    trades: int
    wins: int
    net_usdt: float
    profit_factor: float | None  # None when there is no losing trade
    net_without_best_usdt: float
    max_drawdown_usdt: float  # closed trades only
    fees_usdt: float


def copy_stats(results: Sequence[tuple[float, float]]) -> CopyStats:
    """results = (net pnl, fees) per closed trade, in exit order."""
    pnl = [p for p, _ in results]
    net = math.fsum(pnl)
    gain = math.fsum(p for p in pnl if p > 0)
    loss = -math.fsum(p for p in pnl if p < 0)
    cum = peak = dd = 0.0
    for p in pnl:
        cum += p
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return CopyStats(
        trades=len(pnl),
        wins=sum(1 for p in pnl if p > 0),
        net_usdt=net,
        profit_factor=gain / loss if loss > 0 else None,
        net_without_best_usdt=net - max([p for p in pnl if p > 0], default=0.0),
        max_drawdown_usdt=dd,
        fees_usdt=math.fsum(f for _, f in results),
    )
