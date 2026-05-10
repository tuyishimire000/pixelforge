"""add_task_datasets_table

Revision ID: b7e3d1a4c902
Revises: f3a7c1e2d456
Create Date: 2026-02-12 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b7e3d1a4c902"
down_revision: Union[str, None] = "f3a7c1e2d456"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "task_datasets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.id"), nullable=False, index=True),
        sa.Column("s3_bucket", sa.Text(), nullable=True),
        sa.Column("s3_prefix", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="building"),
        sa.Column("total_episodes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_frames", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_duration_secs", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("total_bytes", sa.BigInteger(), nullable=True),
        sa.Column("source_collection_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("qc_filter_used", sa.String(50), nullable=True),
        sa.Column("skipped_episodes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("task_datasets")
