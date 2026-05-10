"""add approval_status to stations

Revision ID: 5a2aab901f8f
Revises: 285b229ff49f
Create Date: 2026-02-08 01:19:40.405224

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '5a2aab901f8f'
down_revision: Union[str, Sequence[str], None] = '285b229ff49f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create the enum type explicitly (01-01 decision)
    op.execute("CREATE TYPE approval_status AS ENUM ('pending', 'approved', 'rejected')")

    with op.batch_alter_table('stations', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'approval_status',
            postgresql.ENUM('pending', 'approved', 'rejected', name='approval_status', create_type=False),
            server_default='pending',
            nullable=False,
        ))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('stations', schema=None) as batch_op:
        batch_op.drop_column('approval_status')

    op.execute("DROP TYPE IF EXISTS approval_status")
