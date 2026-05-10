"""add qc_config and qc_assignments

Revision ID: 1b4ea1426edc
Revises: c1d023f09a84
Create Date: 2026-02-14 01:30:42.198448

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '1b4ea1426edc'
down_revision: Union[str, Sequence[str], None] = 'c1d023f09a84'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add qc_review to task_type enum
    op.execute("ALTER TYPE task_type ADD VALUE IF NOT EXISTS 'qc_review'")

    op.create_table('qc_assignments',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('collection_id', sa.String(length=36), nullable=False),
    sa.Column('qc_result_id', sa.String(length=36), nullable=False),
    sa.Column('reviewer_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.Enum('pending', 'reviewed', name='qc_assignment_status', create_constraint=False), nullable=False),
    sa.Column('assigned_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['collection_id'], ['task_collections.id'], ),
    sa.ForeignKeyConstraint(['qc_result_id'], ['qc_results.id'], ),
    sa.ForeignKeyConstraint(['reviewer_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('qc_result_id', name='uq_qc_assignment_result')
    )
    op.create_index('ix_qc_assignments_collection_id', 'qc_assignments', ['collection_id'])
    op.create_index('ix_qc_assignments_reviewer_id', 'qc_assignments', ['reviewer_id'])

    op.add_column('tasks', sa.Column('qc_config', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('tasks', 'qc_config')
    op.drop_index('ix_qc_assignments_reviewer_id', 'qc_assignments')
    op.drop_index('ix_qc_assignments_collection_id', 'qc_assignments')
    op.drop_table('qc_assignments')
