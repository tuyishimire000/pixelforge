"""add updated_at to tasks episodes users stations qc_results

Revision ID: b0f012b98b73
Revises: 550de6e1b216
Create Date: 2026-02-13 13:35:42.154442

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b0f012b98b73'
down_revision: Union[str, Sequence[str], None] = '550de6e1b216'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ['tasks', 'episodes', 'users', 'stations', 'qc_results']


def upgrade() -> None:
    """Add updated_at column to core models, backfill from created_at."""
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
