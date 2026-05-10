"""add teleop to station_type enum

Revision ID: a5342416b868
Revises: 745d7b07fe2b
Create Date: 2026-02-09 13:51:56.175285

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a5342416b868'
down_revision: Union[str, Sequence[str], None] = '745d7b07fe2b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE station_type ADD VALUE IF NOT EXISTS 'teleop'")


def downgrade() -> None:
    # PostgreSQL does not support removing enum values; recreate if needed.
    pass
