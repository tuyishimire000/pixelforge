"""add qc_claimed_at to ego_episodes

Revision ID: 0db8a9a597f9
Revises: c9d0e1f2a3b4
Create Date: 2026-03-23 14:50:38.088624

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0db8a9a597f9'
down_revision: Union[str, Sequence[str], None] = 'c9d0e1f2a3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('ego_episodes', sa.Column('qc_claimed_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('ego_episodes', 'qc_claimed_at')
