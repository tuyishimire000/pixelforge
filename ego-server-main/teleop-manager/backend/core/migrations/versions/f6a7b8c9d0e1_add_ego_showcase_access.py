"""add ego_showcase_access table

Revision ID: f6a7b8c9d0e1
Revises: c5d6e7f8a9b0
Create Date: 2026-03-18 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "c5d6e7f8a9b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ego_showcase_access",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("customer_name", sa.String(255), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("code_prefix", sa.String(8), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_ego_showcase_access_code_hash", "ego_showcase_access", ["code_hash"])


def downgrade() -> None:
    op.drop_index("ix_ego_showcase_access_code_hash", table_name="ego_showcase_access")
    op.drop_table("ego_showcase_access")
