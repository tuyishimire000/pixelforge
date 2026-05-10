"""Add operator_shifts table.

Revision ID: a1b2c3d4e501
Revises: ce01e00c33e5
Create Date: 2026-02-12 17:33:00.000000
"""
from typing import Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e501"
down_revision: Union[str, None] = "ce01e00c33e5"
branch_labels: Union[str, None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_table("operator_shifts")
