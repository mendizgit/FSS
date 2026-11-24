"""macd_paper_trades + macd_paper_state: MACD triple-divergence paper test

Revision ID: b9d4e6a1c372
Revises: a7c2e5d9b310
Create Date: 2026-11-22 18:00:00.000000

Non-destructive: only creates two new tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b9d4e6a1c372"
down_revision: str | Sequence[str] | None = "a7c2e5d9b310"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "macd_paper_trades",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("side", sa.String(length=5), nullable=False),
        sa.Column("units", sa.SmallInteger(), nullable=False),
        sa.Column("rsi_div", sa.Boolean(), nullable=False),
        sa.Column("vol_div", sa.Boolean(), nullable=False),
        sa.Column("entry_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exit_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=False),
        sa.Column("exit_reason", sa.String(length=8), nullable=False),
        sa.Column("risk_usd", sa.Float(), nullable=False),
        sa.Column("rr_plan", sa.Float(), nullable=False),
        sa.Column("lev_req", sa.Float(), nullable=False),
        sa.Column("fee_free", sa.Boolean(), nullable=False),
        sa.Column("fees_usdt", sa.Float(), nullable=False),
        sa.Column("pnl_usdt", sa.Float(), nullable=False),
        sa.Column("r_multiple", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_macd_paper_trades"),
        sa.UniqueConstraint("symbol", "entry_at", name="uq_macd_paper_trade"),
    )
    op.create_index("ix_macd_paper_trades_exit_at", "macd_paper_trades", ["exit_at"])
    op.create_table(
        "macd_paper_state",
        sa.Column("id", sa.SmallInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_minute", sa.BigInteger(), nullable=False),
        sa.Column("state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_macd_paper_state"),
    )


def downgrade() -> None:
    op.drop_table("macd_paper_state")
    op.drop_index("ix_macd_paper_trades_exit_at", table_name="macd_paper_trades")
    op.drop_table("macd_paper_trades")
