"""add minio credentials to facilities

Revision ID: a1b2c3d4e5f0
Revises: f0a1b2c3d4e5
Create Date: 2026-03-01 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f0"
down_revision: Union[str, None] = "f0a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "facilities",
        sa.Column("minio_access_key", sa.Text(), nullable=False, server_default="teleop-admin"),
    )
    op.add_column(
        "facilities",
        sa.Column("minio_secret_key", sa.Text(), nullable=False, server_default="changeme-in-production"),
    )
    op.add_column(
        "facilities",
        sa.Column("minio_bucket", sa.String(255), nullable=False, server_default="teleop-staging"),
    )
    op.add_column(
        "facilities",
        sa.Column("minio_region", sa.String(50), nullable=False, server_default="us-east-1"),
    )


def downgrade() -> None:
    op.drop_column("facilities", "minio_region")
    op.drop_column("facilities", "minio_bucket")
    op.drop_column("facilities", "minio_secret_key")
    op.drop_column("facilities", "minio_access_key")
