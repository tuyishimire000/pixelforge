"""drop ego_processing_jobs table and source_job_id FK

The ego_processing_jobs table was never backed by an ORM model.
Pipeline progress is tracked inline on ego_episodes (proxy_status)
and ego_segments (status, clean_key, hamer_key, rrd_key, overlay_key).

Revision ID: b7c8d9e0f1a2
Revises: a4b5c6d7e8f9
Create Date: 2026-03-23 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b7c8d9e0f1a2"
down_revision: Union[str, None] = "a4b5c6d7e8f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Drop the FK + column from ego_segments first
    op.drop_index("ix_ego_segments_source_job_id", table_name="ego_segments")
    op.drop_column("ego_segments", "source_job_id")

    # Now drop the orphaned table
    op.drop_table("ego_processing_jobs")


def downgrade() -> None:
    op.create_table(
        "ego_processing_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("episode_id", sa.String(36), sa.ForeignKey("ego_episodes.id"), nullable=False, index=True),
        sa.Column("pipeline_type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(50), nullable=False, server_default="pending", index=True),
        sa.Column("stage", sa.String(50), nullable=True),
        sa.Column("config", postgresql.JSONB(), nullable=True),
        sa.Column("output_key", sa.Text(), nullable=True),
        sa.Column("output_metadata", postgresql.JSONB(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.add_column(
        "ego_segments",
        sa.Column("source_job_id", sa.String(36), sa.ForeignKey("ego_processing_jobs.id"), nullable=True),
    )
    op.create_index("ix_ego_segments_source_job_id", "ego_segments", ["source_job_id"])
