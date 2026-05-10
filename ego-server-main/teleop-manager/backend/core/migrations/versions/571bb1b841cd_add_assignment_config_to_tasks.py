"""add assignment_config to tasks

Revision ID: 571bb1b841cd
Revises: d940707daa9b
Create Date: 2026-02-21 03:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = '571bb1b841cd'
down_revision: Union[str, Sequence[str], None] = 'd940707daa9b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add assignment_config JSONB column to tasks."""
    op.add_column('tasks', sa.Column('assignment_config', JSONB(), nullable=True))


def downgrade() -> None:
    """Remove assignment_config from tasks."""
    op.drop_column('tasks', 'assignment_config')
