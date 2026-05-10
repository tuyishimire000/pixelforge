"""add review_priority to tasks and ego_datasets

Revision ID: 88586cef4214
Revises: 728a49ca59b1
Create Date: 2026-03-25 02:48:09.938862

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '88586cef4214'
down_revision: Union[str, Sequence[str], None] = '728a49ca59b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('tasks', sa.Column('review_priority', sa.Integer(), server_default='0', nullable=False))
    op.add_column('ego_datasets', sa.Column('review_priority', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('ego_datasets', 'review_priority')
    op.drop_column('tasks', 'review_priority')
