"""add dataset_episodes + incremental aggregation columns

Revision ID: c2d3e4f5a6b7
Revises: b1a2c3d4e5f6
Create Date: 2026-03-20 12:00:00.000000+00:00
"""
from alembic import op
import sqlalchemy as sa

revision = "c2d3e4f5a6b7"
down_revision = "b1a2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Create dataset_episodes ledger table
    op.create_table(
        "dataset_episodes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("dataset_id", sa.String(36), sa.ForeignKey("task_datasets.id"), nullable=False, index=True),
        sa.Column("episode_id", sa.String(36), sa.ForeignKey("episodes.id"), nullable=False),
        sa.Column("dataset_index", sa.Integer(), nullable=False),
        sa.Column("source_prefix", sa.Text(), nullable=False),
        sa.Column("source_ep_index", sa.Integer(), nullable=False),
        sa.Column("frame_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_secs", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("parquet_synced", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("videos_synced", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("dataset_id", "episode_id", name="uq_dataset_episode"),
    )

    # 2. Add incremental sync columns to task_datasets
    op.add_column("task_datasets", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("task_datasets", sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("task_datasets", sa.Column("episode_hash", sa.Text(), nullable=True))

    # 3. Backfill existing ready datasets
    op.execute("""
        UPDATE task_datasets
        SET last_synced_at = completed_at
        WHERE status = 'ready' AND completed_at IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_column("task_datasets", "episode_hash")
    op.drop_column("task_datasets", "last_synced_at")
    op.drop_column("task_datasets", "version")
    op.drop_table("dataset_episodes")
