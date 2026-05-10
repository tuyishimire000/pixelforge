"""add ego station type and dataset assignment columns

Add 'ego' to station_type enum. Add station_id FK and target_episodes
to ego_datasets for device assignment.

Revision ID: 77f108ced33e
Revises: f6a7b8c9d0e1
Create Date: 2026-03-19 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "77f108ced33e"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add 'ego' to station_type enum
    op.execute("ALTER TYPE station_type ADD VALUE IF NOT EXISTS 'ego'")

    # Add assignment columns to ego_datasets
    op.add_column(
        "ego_datasets",
        sa.Column("station_id", sa.String(36), sa.ForeignKey("stations.id"), nullable=True),
    )
    op.add_column(
        "ego_datasets",
        sa.Column("target_episodes", sa.Integer(), nullable=True),
    )
    op.create_index("ix_ego_datasets_station_id", "ego_datasets", ["station_id"])


def downgrade() -> None:
    op.drop_index("ix_ego_datasets_station_id", table_name="ego_datasets")
    op.drop_column("ego_datasets", "target_episodes")
    op.drop_column("ego_datasets", "station_id")
    # PostgreSQL does not support removing enum values
