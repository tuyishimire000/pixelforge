"""default cloud_sync_status to direct

Revision ID: a1b2c3d4e5f7
Revises: d8f2e3a4b5c6
Create Date: 2026-03-17 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, None] = "d8f2e3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "dataset_uploads",
        "cloud_sync_status",
        server_default="direct",
    )


def downgrade() -> None:
    op.alter_column(
        "dataset_uploads",
        "cloud_sync_status",
        server_default="local_only",
    )
