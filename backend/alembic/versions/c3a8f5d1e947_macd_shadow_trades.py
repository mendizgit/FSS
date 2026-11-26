"""macd_shadow_trades: closed trades of the MACD paper shadow copy (session-open filter)

Revision ID: c3a8f5d1e947
Revises: b9d4e6a1c372
Create Date: 2026-11-26 05:00:00.000000

Non-destructive: only creates one new table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3a8f5d1e947"
down_revision: str | Sequence[str] | None = "b9d4e6a1c372"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # same shape as the live table (columns, defaults, indexes); constraint names set below
    op.execute("CREATE TABLE macd_shadow_trades (LIKE macd_paper_trades)")
    op.execute("CREATE SEQUENCE macd_shadow_trades_id_seq OWNED BY macd_shadow_trades.id")
    op.alter_column(
        "macd_shadow_trades",
        "id",
        server_default=sa.text("nextval('macd_shadow_trades_id_seq')"),
    )
    op.create_primary_key("pk_macd_shadow_trades", "macd_shadow_trades", ["id"])
    op.create_unique_constraint(
        "uq_macd_shadow_trade", "macd_shadow_trades", ["symbol", "entry_at"]
    )
    op.create_index("ix_macd_shadow_trades_exit_at", "macd_shadow_trades", ["exit_at"])


def downgrade() -> None:
    op.drop_table("macd_shadow_trades")
