"""add_qc_v2_metrics_columns

Revision ID: f3a7c1e2d456
Revises: 8d4c80e1bfe6
Create Date: 2026-02-11 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f3a7c1e2d456"
down_revision: Union[str, None] = "8d4c80e1bfe6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("qc_results", sa.Column("mean_jerk", sa.Float(), nullable=True))
    op.add_column("qc_results", sa.Column("max_jerk", sa.Float(), nullable=True))
    op.add_column("qc_results", sa.Column("mean_action_norm", sa.Float(), nullable=True))
    op.add_column("qc_results", sa.Column("max_action_norm", sa.Float(), nullable=True))
    op.add_column("qc_results", sa.Column("idle_frame_count", sa.Integer(), nullable=True))
    op.add_column("qc_results", sa.Column("duration_zscore", sa.Float(), nullable=True))
    op.add_column("qc_results", sa.Column("start_state", postgresql.JSONB(), nullable=True))
    op.add_column("qc_results", sa.Column("end_state", postgresql.JSONB(), nullable=True))
    op.add_column("qc_results", sa.Column("video_frame_aligned", sa.Boolean(), nullable=True))
    op.add_column("qc_results", sa.Column("video_frame_count", sa.Integer(), nullable=True))
    op.add_column("qc_results", sa.Column("parquet_frame_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("qc_results", "parquet_frame_count")
    op.drop_column("qc_results", "video_frame_count")
    op.drop_column("qc_results", "video_frame_aligned")
    op.drop_column("qc_results", "end_state")
    op.drop_column("qc_results", "start_state")
    op.drop_column("qc_results", "duration_zscore")
    op.drop_column("qc_results", "idle_frame_count")
    op.drop_column("qc_results", "max_action_norm")
    op.drop_column("qc_results", "mean_action_norm")
    op.drop_column("qc_results", "max_jerk")
    op.drop_column("qc_results", "mean_jerk")
