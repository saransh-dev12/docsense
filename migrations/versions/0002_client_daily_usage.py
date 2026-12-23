"""Per-visitor daily question counter.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "client_daily_usage",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("client", sa.String(length=64), primary_key=True),
        sa.Column("calls", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("client_daily_usage")
