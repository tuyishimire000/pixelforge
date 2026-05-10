"""drop operator_shifts clock-in/out table

Revision ID: 74fa22ed2c04
Revises: 0db8a9a597f9
Create Date: 2026-03-23 15:35:37.904454

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '74fa22ed2c04'
down_revision: Union[str, Sequence[str], None] = '0db8a9a597f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Only drop the clock-in/out table; schedule tables are retained.
    op.drop_table("operator_shifts")


def downgrade() -> None:
    op.create_table(
        "operator_shifts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("operator_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("clock_in", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("clock_out", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_secs", sa.Numeric, nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
