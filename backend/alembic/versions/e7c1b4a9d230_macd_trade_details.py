"""macd trade plan details: nullable JSONB column on the live and shadow trade tables

Revision ID: e7c1b4a9d230
Revises: c3a8f5d1e947
Create Date: 2026-11-26 14:00:00.000000

Non-destructive: only adds a nullable column; earlier rows stay NULL.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e7c1b4a9d230"
down_revision: str | Sequence[str] | None = "c3a8f5d1e947"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("macd_paper_trades", "macd_shadow_trades")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("details", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "details")
