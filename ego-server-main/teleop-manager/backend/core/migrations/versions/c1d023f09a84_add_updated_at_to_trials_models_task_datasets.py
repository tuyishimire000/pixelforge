"""add updated_at to trials models task_datasets

Revision ID: c1d023f09a84
Revises: b0f012b98b73
Create Date: 2026-02-13 13:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c1d023f09a84'
down_revision: Union[str, Sequence[str], None] = 'b0f012b98b73'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ['trials', 'models', 'task_datasets']


def upgrade() -> None:
    """Add updated_at to eval/dagger models, backfill from created_at."""
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column('updated_at', sa.DateTime(timezone=True),
                          server_default=sa.text('now()'), nullable=False)
            )
        op.execute(f"UPDATE {table} SET updated_at = created_at")


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('updated_at')
