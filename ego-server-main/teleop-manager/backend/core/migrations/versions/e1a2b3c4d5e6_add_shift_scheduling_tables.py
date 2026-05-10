"""add shift scheduling tables

Revision ID: e1a2b3c4d5e6
Revises: d8f2e3a4b5c6
Create Date: 2026-03-17 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e1a2b3c4d5e6"
down_revision: Union[str, None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shift_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "shift_template_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "template_id", sa.String(36),
            sa.ForeignKey("shift_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day_of_week", sa.Integer(), nullable=False),
        sa.Column("shift_type", sa.String(20), nullable=False),
        sa.Column("operator_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.UniqueConstraint(
            "template_id", "day_of_week", "shift_type", "operator_id",
            name="uq_template_day_shift_operator",
        ),
    )
    op.create_index("ix_shift_template_entries_template_id", "shift_template_entries", ["template_id"])

    op.create_table(
        "shift_assignments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("shift_type", sa.String(20), nullable=False),
        sa.Column("operator_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("template_id", sa.String(36), sa.ForeignKey("shift_templates.id"), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("date", "shift_type", "operator_id", name="uq_date_shift_operator"),
    )
    op.create_index("ix_shift_assignments_date", "shift_assignments", ["date"])
    op.create_index("ix_shift_assignments_operator_id", "shift_assignments", ["operator_id"])

    op.create_table(
        "shift_collection_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "shift_assignment_id", sa.String(36),
            sa.ForeignKey("shift_assignments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "collection_id", sa.String(36),
            sa.ForeignKey("task_collections.id"),
            nullable=False,
        ),
        sa.Column("assigned_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("shift_assignment_id", "collection_id", name="uq_shift_collection"),
    )
    op.create_index("ix_shift_collection_links_shift_assignment_id", "shift_collection_links", ["shift_assignment_id"])


def downgrade() -> None:
    op.drop_table("shift_collection_links")
    op.drop_table("shift_assignments")
    op.drop_table("shift_template_entries")
    op.drop_table("shift_templates")
