"""add_recording_to_station_status_enum

Revision ID: 2fd21082bf38
Revises: a5342416b868
Create Date: 2026-02-09 14:21:14.860863

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '2fd21082bf38'
down_revision: Union[str, Sequence[str], None] = 'a5342416b868'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE station_status ADD VALUE IF NOT EXISTS 'recording'")


def downgrade() -> None:
    # PostgreSQL does not support removing enum values; rename-and-recreate
    # is possible but risky. Leaving as no-op for safety.
    pass
