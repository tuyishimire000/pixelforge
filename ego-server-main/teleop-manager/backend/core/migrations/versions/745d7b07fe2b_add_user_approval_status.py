"""add user approval_status

Revision ID: 745d7b07fe2b
Revises: 1996f526b2e3
Create Date: 2026-02-09 03:53:04.487294

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '745d7b07fe2b'
down_revision: Union[str, Sequence[str], None] = '1996f526b2e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add approval_status column to users table (mirrors station approval pattern)."""
    op.execute("CREATE TYPE user_approval_status AS ENUM ('pending', 'approved', 'rejected')")

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'approval_status',
            postgresql.ENUM('pending', 'approved', 'rejected', name='user_approval_status', create_type=False),
            server_default='approved',
            nullable=False,
        ))


def downgrade() -> None:
    """Remove approval_status column from users table."""
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('approval_status')

    op.execute("DROP TYPE IF EXISTS user_approval_status")
