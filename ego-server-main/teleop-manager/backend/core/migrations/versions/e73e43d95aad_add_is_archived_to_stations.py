"""add is_archived to stations

Revision ID: e73e43d95aad
Revises: fbae635a393f
Create Date: 2026-03-04 22:35:18.434647

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e73e43d95aad'
down_revision: Union[str, Sequence[str], None] = 'fbae635a393f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('stations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_archived', sa.Boolean(), server_default='false', nullable=False))
        batch_op.create_index(batch_op.f('ix_stations_is_archived'), ['is_archived'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('stations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_stations_is_archived'))
        batch_op.drop_column('is_archived')
