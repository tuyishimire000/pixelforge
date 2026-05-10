"""add is_archived to tasks

Revision ID: e5f7a2b3c401
Revises: d4b9e3f6a012
Create Date: 2026-02-12 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5f7a2b3c401'
down_revision: Union[str, None] = 'd4b9e3f6a012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('tasks', sa.Column('is_archived', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    op.drop_column('tasks', 'is_archived')
