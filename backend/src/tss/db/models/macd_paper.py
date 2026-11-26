"""MACD triple-divergence paper test: closed dummy-money trades + the engine state.

Analysis only: nothing here is an order. The state row lets a worker restart resume pending
orders, the open position and the day's account exactly where they stopped.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, Float, Index, SmallInteger, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from tss.db.base import Base, UTCDateTime


class _TradeColumns:
    """Columns shared by the live and the shadow trade tables."""

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(
        String(12)
    )  # REG_BEAR / REG_BULL / HID_BULL / HID_BEAR / MACD_FAIL
    side: Mapped[str] = mapped_column(String(5))  # LONG / SHORT
    units: Mapped[int] = mapped_column(SmallInteger)
    rsi_div: Mapped[bool] = mapped_column(Boolean)
    vol_div: Mapped[bool] = mapped_column(Boolean)
    entry_at: Mapped[datetime] = mapped_column(UTCDateTime)
    exit_at: Mapped[datetime] = mapped_column(UTCDateTime)
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float] = mapped_column(Float)
    exit_reason: Mapped[str] = mapped_column(String(8))  # SL / BE / TP1 / TP2 / EOD / DATA_GAP
    risk_usd: Mapped[float] = mapped_column(Float)
    rr_plan: Mapped[float] = mapped_column(Float)
    lev_req: Mapped[float] = mapped_column(Float)
    fee_free: Mapped[bool] = mapped_column(Boolean)
    fees_usdt: Mapped[float] = mapped_column(Float)
    pnl_usdt: Mapped[float] = mapped_column(Float)  # net of fees
    r_multiple: Mapped[float] = mapped_column(Float)
    # trade plan (Engine.trade_details); NULL for trades closed before it was recorded
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class MacdPaperTrade(_TradeColumns, Base):
    __tablename__ = "macd_paper_trades"
    __table_args__ = (
        UniqueConstraint("symbol", "entry_at", name="uq_macd_paper_trade"),
        Index("ix_macd_paper_trades_exit_at", "exit_at"),
    )


class MacdShadowTrade(_TradeColumns, Base):
    """Closed trades of the shadow copy (session-open filter on). Never mixed with live totals."""

    __tablename__ = "macd_shadow_trades"
    __table_args__ = (
        UniqueConstraint("symbol", "entry_at", name="uq_macd_shadow_trade"),
        Index("ix_macd_shadow_trades_exit_at", "exit_at"),
    )


class MacdPaperState(Base):
    __tablename__ = "macd_paper_state"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)  # 1 = live, 2 = shadow
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_minute: Mapped[int] = mapped_column(BigInteger)  # last processed 1m bar (epoch minute)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB)
