"""add progress to task_datasets

Revision ID: a109fea01308
Revises: b2c3d4e5f6a7
Create Date: 2026-02-13 03:29:19.410905

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a109fea01308'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('task_datasets', sa.Column('progress', sa.Float(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('task_datasets', 'progress')
