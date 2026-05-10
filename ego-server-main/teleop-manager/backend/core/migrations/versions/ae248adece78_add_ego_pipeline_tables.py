"""add ego pipeline tables (ego_datasets, ego_episodes, ego_processing_jobs)

Revision ID: ae248adece78
Revises: e73e43d95aad
Create Date: 2026-03-09 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "ae248adece78"
down_revision: Union[str, None] = "e73e43d95aad"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ego_datasets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("tags", postgresql.JSONB(), nullable=True),
        sa.Column("collector_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True, index=True),
        sa.Column("facility_id", sa.String(36), sa.ForeignKey("facilities.id"), nullable=True, index=True),
        sa.Column("device_id", sa.String(255), nullable=True),
        sa.Column("s3_bucket", sa.Text(), nullable=True),
        sa.Column("s3_prefix", sa.Text(), nullable=True),
        sa.Column("episode_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_duration_s", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("total_size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(50), nullable=False, server_default="active", index=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "ego_episodes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("ego_datasets.id"), nullable=False, index=True),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("session_name", sa.String(255), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="uploading", index=True),
        sa.Column("frame_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_s", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("resolution_w", sa.Integer(), nullable=True),
        sa.Column("resolution_h", sa.Integer(), nullable=True),
        sa.Column("fps", sa.Float(), nullable=True),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("s3_key", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("camera_serial", sa.String(100), nullable=True),
        sa.Column("has_depth", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("has_imu", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("intrinsics", postgresql.JSONB(), nullable=True),
        sa.Column("qc_status", sa.String(50), nullable=False, server_default="pending", index=True),
        sa.Column("qc_metrics", postgresql.JSONB(), nullable=True),
        sa.Column("qc_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("qc_notes", sa.Text(), nullable=True),
        sa.Column("qc_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("proxy_video_key", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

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


def downgrade() -> None:
    op.drop_table("ego_processing_jobs")
    op.drop_table("ego_episodes")
    op.drop_table("ego_datasets")
