"""MACD triple-divergence paper test: state row and closed trades."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tss.db.models.macd_paper import MacdPaperState, MacdPaperTrade, MacdShadowTrade
from tss.domain.macd_engine import DATA_GAP

LIVE_STATE_ID = 1
SHADOW_STATE_ID = 2


async def load_state(
    session: AsyncSession, state_id: int = LIVE_STATE_ID
) -> tuple[dict[str, Any], int] | None:
    row = await session.get(MacdPaperState, state_id)
    return None if row is None else (row.state, row.last_minute)


async def save_state(
    session: AsyncSession,
    state: dict[str, Any],
    last_minute: int,
    now: datetime,
    state_id: int = LIVE_STATE_ID,
) -> None:
    stmt = insert(MacdPaperState).values(
        id=state_id, updated_at=now, last_minute=last_minute, state=state
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[MacdPaperState.id],
        set_={"updated_at": now, "last_minute": last_minute, "state": state},
    )
    await session.execute(stmt)


def trade_row(t: dict[str, Any]) -> dict[str, Any]:
    """Engine trade dict -> table row."""
    return {
        "symbol": t["symbol"],
        "kind": t["kind"],
        "side": t["side"],
        "units": t["units"],
        "rsi_div": t["rsi_div"],
        "vol_div": t["vol_div"],
        "entry_at": datetime.fromisoformat(t["entry_t"]).astimezone(UTC),
        "exit_at": datetime.fromisoformat(t["exit_t"]).astimezone(UTC),
        "entry_price": t["entry"],
        "exit_price": t["exit"],
        "exit_reason": t["reason"],
        "risk_usd": t["risk_usd"],
        "rr_plan": t["rr_plan"],
        "lev_req": t["lev"],
        "fee_free": t["fee_free"],
        "fees_usdt": t["fees"],
        "pnl_usdt": t["net"],
        "r_multiple": t["r"],
        "details": t["details"],
    }


async def insert_trades(session: AsyncSession, rows: list[dict[str, Any]]) -> int:
    for r in rows:  # idempotent on (symbol, entry_at)
        await session.execute(insert(MacdPaperTrade).values(r).on_conflict_do_nothing())
    return len(rows)


async def recent_trades(session: AsyncSession, limit: int) -> list[MacdPaperTrade]:
    stmt = select(MacdPaperTrade).order_by(MacdPaperTrade.exit_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars())


async def totals(session: AsyncSession) -> tuple[int, int, float, float]:
    """(trades, wins, net pnl, fees)."""
    stmt = select(
        func.count(),
        func.count().filter(MacdPaperTrade.pnl_usdt > 0),
        func.coalesce(func.sum(MacdPaperTrade.pnl_usdt), 0.0),
        func.coalesce(func.sum(MacdPaperTrade.fees_usdt), 0.0),
    )
    n, w, pnl, fees = (await session.execute(stmt)).one()
    return int(n), int(w), float(pnl), float(fees)


async def insert_shadow_trades(session: AsyncSession, rows: list[dict[str, Any]]) -> None:
    for r in rows:  # idempotent on (symbol, entry_at)
        await session.execute(insert(MacdShadowTrade).values(r).on_conflict_do_nothing())


async def trade_results_since(
    session: AsyncSession, since: datetime, shadow: bool
) -> list[tuple[float, float]]:
    """(net pnl, fees) of one copy's trades entered at or after `since`, in exit order.
    DATA_GAP exits are left out: their result is not a strategy result."""
    t = MacdShadowTrade if shadow else MacdPaperTrade
    stmt = (
        select(t.pnl_usdt, t.fees_usdt)
        .where(t.entry_at >= since, t.exit_reason != DATA_GAP)
        .order_by(t.exit_at, t.id)
    )
    return [(float(p), float(f)) for p, f in (await session.execute(stmt)).all()]
