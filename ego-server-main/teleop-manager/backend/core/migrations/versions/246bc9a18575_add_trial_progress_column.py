"""add_trial_progress_column

Revision ID: 246bc9a18575
Revises: 227377b1b89a
Create Date: 2026-02-19 22:22:02.308662

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '246bc9a18575'
down_revision: Union[str, Sequence[str], None] = '227377b1b89a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add progress column to trials table."""
    with op.batch_alter_table('trials', schema=None) as batch_op:
        batch_op.add_column(sa.Column('progress', sa.Float(), nullable=True))


def downgrade() -> None:
    """Remove progress column from trials table."""
    with op.batch_alter_table('trials', schema=None) as batch_op:
        batch_op.drop_column('progress')
