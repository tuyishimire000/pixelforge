"""add proxy_status to ego_episodes

Revision ID: b5f7a3c9d012
Revises: ae248adece78
Create Date: 2026-03-11 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b5f7a3c9d012"
down_revision: Union[str, None] = "ae248adece78"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ego_episodes",
        sa.Column("proxy_status", sa.String(50), nullable=False, server_default="pending"),
    )
    # Backfill: episodes that already have a proxy_video_key are "ready"
    op.execute(
        "UPDATE ego_episodes SET proxy_status = 'ready' WHERE proxy_video_key IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("ego_episodes", "proxy_status")
