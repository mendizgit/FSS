"""GET /api/macd-paper: the MACD triple-divergence paper account (dummy money, no orders)."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from tss.api.deps import get_config, get_session
from tss.core.settings import AppConfig
from tss.core.time import utc_now
from tss.db.repositories import macd_paper as repo
from tss.domain.paper_compare import CopyStats, copy_stats

router = APIRouter()


class MacdTradeOut(BaseModel):
    id: int
    symbol: str
    kind: str
    side: str
    units: int
    entry_at: datetime
    exit_at: datetime
    entry_price: float
    exit_price: float
    exit_reason: str
    pnl_usdt: float
    fees_usdt: float
    r_multiple: float
    fee_free: bool


class MacdOrderOut(BaseModel):
    """A pending stop entry (status 'armed') or the open position (status 'open')."""

    status: str
    symbol: str
    side: str
    kind: str
    units: int
    entry: float
    stop: float
    tp1: float
    risk_usd: float | None = None


class MacdCopyStatsOut(BaseModel):
    trades: int
    wins: int
    net_usdt: float
    profit_factor: float | None
    net_without_best_usdt: float
    max_drawdown_usdt: float
    fees_usdt: float


class MacdShadowOut(BaseModel):
    """Live vs shadow (session-open filter on), both counted from the shadow start."""

    block_min: int
    started_at: datetime | None
    start_equity: float | None
    equity: float | None
    live: MacdCopyStatsOut | None
    shadow: MacdCopyStatsOut | None
    days: int
    review_min_days: int
    review_min_live_trades: int
    review_ready: bool


class MacdPaperOut(BaseModel):
    enabled: bool
    in_window: bool
    window_utc: str
    start_balance_usdt: float
    equity: float
    day_pnl: float
    halted: str | None
    updated_at: datetime | None
    trades: int
    wins: int
    net_pnl_usdt: float
    fees_usdt: float
    orders: list[MacdOrderOut]
    recent: list[MacdTradeOut]
    skips: dict[str, int]
    cancels: dict[str, int]
    shadow: MacdShadowOut | None


def _stats_out(s: CopyStats) -> MacdCopyStatsOut:
    return MacdCopyStatsOut(**asdict(s))


async def _shadow(session: AsyncSession, cfg: AppConfig, now: datetime) -> MacdShadowOut | None:
    c = cfg.thresholds.macd_paper
    sc = c.shadow
    if not sc.enabled:
        return None
    out = MacdShadowOut(
        block_min=sc.session_open_block_min,
        started_at=None,
        start_equity=None,
        equity=None,
        live=None,
        shadow=None,
        days=0,
        review_min_days=sc.review_min_days,
        review_min_live_trades=sc.review_min_live_trades,
        review_ready=False,
    )
    row = await repo.load_state(session, repo.SHADOW_STATE_ID)
    if row is None:
        return out
    state = row[0]
    started = datetime.fromisoformat(state["shadow_meta"]["started_at"])
    live = copy_stats(await repo.trade_results_since(session, started, shadow=False))
    shadow = copy_stats(await repo.trade_results_since(session, started, shadow=True))
    offset = c.window_utc_minutes()[0]
    # trading-day boundaries passed since the start (the partial first day does not count)
    days = (int(now.timestamp()) // 60 - offset) // 1440 - (
        int(started.timestamp()) // 60 - offset
    ) // 1440
    days = max(0, days - 1)
    out.started_at = started
    out.start_equity = state["shadow_meta"]["start_equity"]
    out.equity = state["equity"]
    out.live, out.shadow = _stats_out(live), _stats_out(shadow)
    out.days = days
    out.review_ready = live.trades >= sc.review_min_live_trades and days >= sc.review_min_days
    return out


def _orders(state: dict[str, Any]) -> list[MacdOrderOut]:
    out: list[MacdOrderOut] = []
    for name, d in state.get("syms", {}).items():
        pos, arm = d.get("pos"), d.get("arm")
        if pos:
            st, plan = pos["setup"], pos["plan"]
            out.append(
                MacdOrderOut(
                    status="open",
                    symbol=name,
                    side="LONG" if st["d"] > 0 else "SHORT",
                    kind=st["kind"],
                    units=st["units"],
                    entry=pos["entry"],
                    stop=pos["sl"],
                    tp1=plan["tp1"],
                    risk_usd=pos["sizing"]["risk_usd"],
                )
            )
        if arm:
            st, plan = arm["setup"], arm["plan"]
            out.append(
                MacdOrderOut(
                    status="armed",
                    symbol=name,
                    side="LONG" if st["d"] > 0 else "SHORT",
                    kind=st["kind"],
                    units=st["units"],
                    entry=plan["entry"],
                    stop=plan["sl"],
                    tp1=plan["tp1"],
                    risk_usd=arm["sizing"]["risk_usd"],
                )
            )
    return sorted(out, key=lambda o: (o.status != "open", o.symbol))


@router.get("/macd-paper", response_model=MacdPaperOut)
async def macd_paper(
    session: Annotated[AsyncSession, Depends(get_session)],
    cfg: Annotated[AppConfig, Depends(get_config)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> MacdPaperOut:
    c = cfg.thresholds.macd_paper
    saved = await repo.load_state(session)
    state: dict[str, Any] = saved[0] if saved else {}
    n, wins, net, fees = await repo.totals(session)
    rows = await repo.recent_trades(session, limit)
    now = utc_now()
    return MacdPaperOut(
        enabled=c.enabled,
        in_window=c.in_window(now.astimezone(UTC).hour * 60 + now.astimezone(UTC).minute),
        # field name kept for the web type; value is IST
        window_utc=f"{c.window_start_ist}-{c.window_end_ist} IST",
        start_balance_usdt=c.start_balance_usdt,
        equity=state.get("equity", c.start_balance_usdt),
        day_pnl=state.get("day_pnl", 0.0),
        halted=state.get("halted"),
        updated_at=datetime.fromtimestamp(saved[1] * 60, UTC) if saved else None,
        trades=n,
        wins=wins,
        net_pnl_usdt=net,
        fees_usdt=fees,
        orders=_orders(state),
        recent=[
            MacdTradeOut(
                id=r.id,
                symbol=r.symbol,
                kind=r.kind,
                side=r.side,
                units=r.units,
                entry_at=r.entry_at,
                exit_at=r.exit_at,
                entry_price=r.entry_price,
                exit_price=r.exit_price,
                exit_reason=r.exit_reason,
                pnl_usdt=r.pnl_usdt,
                fees_usdt=r.fees_usdt,
                r_multiple=r.r_multiple,
                fee_free=r.fee_free,
            )
            for r in rows
        ],
        skips=state.get("skips", {}),
        cancels=state.get("cancels", {}),
        shadow=await _shadow(session, cfg, now),
    )
