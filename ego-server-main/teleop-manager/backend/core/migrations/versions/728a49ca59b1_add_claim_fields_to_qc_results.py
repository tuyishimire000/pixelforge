"""add claim fields to qc_results

Revision ID: 728a49ca59b1
Revises: e6f7a8b9c0d1
Create Date: 2026-03-25 02:01:06.768895

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '728a49ca59b1'
down_revision: Union[str, Sequence[str], None] = 'e6f7a8b9c0d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add claimed_by and claimed_at to qc_results for queue-based review."""
    conn = op.get_bind()
    conn.execute(sa.text(
        "ALTER TABLE qc_results ADD COLUMN IF NOT EXISTS claimed_by VARCHAR(36) REFERENCES users(id)"
    ))
    conn.execute(sa.text(
        "ALTER TABLE qc_results ADD COLUMN IF NOT EXISTS claimed_at TIMESTAMPTZ"
    ))
    conn.execute(sa.text(
        "CREATE INDEX IF NOT EXISTS ix_qc_results_claimed_by ON qc_results (claimed_by)"
    ))


def downgrade() -> None:
    """Remove claim fields from qc_results."""
    with op.batch_alter_table('qc_results', schema=None) as batch_op:
        batch_op.drop_constraint('fk_qc_results_claimed_by_users', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_qc_results_claimed_by'))
        batch_op.drop_column('claimed_at')
        batch_op.drop_column('claimed_by')
