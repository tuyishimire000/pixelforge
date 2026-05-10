"""ego integration columns

Add columns to ego_episodes and ego_segments for the local-ego pipeline
integration: category, subcategory, suggested_intervals, camera_info,
clean_key, hamer_key, rrd_key, overlay_key, hand_coverage,
mean_hand_confidence, egodex_keys.

Revision ID: e1a2b3c4d5f6
Revises: d8f2e3a4b5c6
Create Date: 2026-03-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e1a2b3c4d5f6"
down_revision: Union[str, None] = "d8f2e3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ego_episodes: add integration columns
    op.add_column("ego_episodes", sa.Column("category", sa.Text(), nullable=True))
    op.add_column("ego_episodes", sa.Column("subcategory", sa.Text(), nullable=True))
    op.add_column("ego_episodes", sa.Column("suggested_intervals", postgresql.JSONB(), nullable=True))
    op.add_column("ego_episodes", sa.Column("camera_info", postgresql.JSONB(), nullable=True))

    # ego_segments: add pipeline output columns
    op.add_column("ego_segments", sa.Column("clean_key", sa.Text(), nullable=True))
    op.add_column("ego_segments", sa.Column("hamer_key", sa.Text(), nullable=True))
    op.add_column("ego_segments", sa.Column("rrd_key", sa.Text(), nullable=True))
    op.add_column("ego_segments", sa.Column("overlay_key", sa.Text(), nullable=True))
    op.add_column("ego_segments", sa.Column("hand_coverage", sa.Float(), nullable=True))
    op.add_column("ego_segments", sa.Column("mean_hand_confidence", sa.Float(), nullable=True))
    op.add_column("ego_segments", sa.Column("camera_info", postgresql.JSONB(), nullable=True))
    op.add_column("ego_segments", sa.Column("category", sa.Text(), nullable=True))
    op.add_column("ego_segments", sa.Column("subcategory", sa.Text(), nullable=True))
    op.add_column("ego_segments", sa.Column("egodex_keys", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    # ego_segments: drop pipeline output columns
    op.drop_column("ego_segments", "egodex_keys")
    op.drop_column("ego_segments", "subcategory")
    op.drop_column("ego_segments", "category")
    op.drop_column("ego_segments", "camera_info")
    op.drop_column("ego_segments", "mean_hand_confidence")
    op.drop_column("ego_segments", "hand_coverage")
    op.drop_column("ego_segments", "overlay_key")
    op.drop_column("ego_segments", "rrd_key")
    op.drop_column("ego_segments", "hamer_key")
    op.drop_column("ego_segments", "clean_key")

    # ego_episodes: drop integration columns
    op.drop_column("ego_episodes", "camera_info")
    op.drop_column("ego_episodes", "suggested_intervals")
    op.drop_column("ego_episodes", "subcategory")
    op.drop_column("ego_episodes", "category")
