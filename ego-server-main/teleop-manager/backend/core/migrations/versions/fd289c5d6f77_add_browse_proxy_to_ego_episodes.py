"""add browse_proxy columns to ego_episodes

Revision ID: fd289c5d6f77
Revises: 77f108ced33e
Create Date: 2026-03-19 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "fd289c5d6f77"
down_revision: Union[str, None] = "77f108ced33e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ego_episodes",
        sa.Column("browse_proxy_status", sa.String(50), nullable=False, server_default="pending"),
    )
    op.add_column(
        "ego_episodes",
        sa.Column("browse_proxy_key", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ego_episodes", "browse_proxy_key")
    op.drop_column("ego_episodes", "browse_proxy_status")
