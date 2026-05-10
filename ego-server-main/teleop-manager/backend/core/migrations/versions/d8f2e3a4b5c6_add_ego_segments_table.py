"""add ego_segments table

Revision ID: d8f2e3a4b5c6
Revises: c7e1d4f2a891
Create Date: 2026-03-12 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
revision: str = "d8f2e3a4b5c6"
down_revision: Union[str, None] = "c7e1d4f2a891"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ego_segments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("episode_id", sa.String(36), sa.ForeignKey("ego_episodes.id"), nullable=False, index=True),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("ego_datasets.id"), nullable=False, index=True),
        sa.Column("source_job_id", sa.String(36), sa.ForeignKey("ego_processing_jobs.id"), nullable=True, index=True),
        sa.Column("start_s", sa.Float(), nullable=False),
        sa.Column("end_s", sa.Float(), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=True),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="pending", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("ego_segments")
