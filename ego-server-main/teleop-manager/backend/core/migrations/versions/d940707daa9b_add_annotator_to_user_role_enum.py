"""add annotator to user_role enum

Revision ID: d940707daa9b
Revises: 2fe5273c4ecb
Create Date: 2026-02-20 07:00:50.839905

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd940707daa9b'
down_revision: Union[str, Sequence[str], None] = '2fe5273c4ecb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'annotator'")


def downgrade() -> None:
    # PostgreSQL does not support removing enum values; no-op.
    pass
