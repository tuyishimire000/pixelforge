"""add updated_at to task_collections

Revision ID: 550de6e1b216
Revises: a109fea01308
Create Date: 2026-02-13 13:27:17.203277

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '550de6e1b216'
down_revision: Union[str, Sequence[str], None] = 'a109fea01308'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add updated_at column to task_collections, defaulting to created_at for existing rows."""
    with op.batch_alter_table('task_collections', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False)
        )
    # Backfill: set updated_at = created_at for existing rows
    op.execute("UPDATE task_collections SET updated_at = created_at")


def downgrade() -> None:
    with op.batch_alter_table('task_collections', schema=None) as batch_op:
        batch_op.drop_column('updated_at')
