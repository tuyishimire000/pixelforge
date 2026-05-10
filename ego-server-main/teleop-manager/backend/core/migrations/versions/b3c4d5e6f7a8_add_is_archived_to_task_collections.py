"""add is_archived to task_collections

Revision ID: b3c4d5e6f7a8
Revises: 01820830b417
Create Date: 2026-02-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b3c4d5e6f7a8'
down_revision: Union[str, None] = '01820830b417'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('task_collections', sa.Column('is_archived', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    op.drop_column('task_collections', 'is_archived')
