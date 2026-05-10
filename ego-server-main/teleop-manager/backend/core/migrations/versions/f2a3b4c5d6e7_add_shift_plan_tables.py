"""add shift plan tables

Revision ID: f2a3b4c5d6e7
Revises: e1a2b3c4d5e6
Create Date: 2026-03-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, None] = "e1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shift_plans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False, index=True),
        sa.Column("shift_type", sa.String(20), nullable=False),
        sa.Column("collection_id", sa.String(36), sa.ForeignKey("task_collections.id"), nullable=False),
        sa.Column("target_episodes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("date", "shift_type", "collection_id", name="uq_shift_plan_date_type_collection"),
    )

    op.create_table(
        "shift_plan_operators",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "shift_plan_id",
            sa.String(36),
            sa.ForeignKey("shift_plans.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("operator_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("shift_plan_id", "operator_id", name="uq_shift_plan_operator"),
    )


def downgrade() -> None:
    op.drop_table("shift_plan_operators")
    op.drop_table("shift_plans")
