"""add ensemble_runs table

Revision ID: 227377b1b89a
Revises: a1331a6e48a2
Create Date: 2026-02-19 06:44:10.450727

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '227377b1b89a'
down_revision: Union[str, Sequence[str], None] = 'a1331a6e48a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('ensemble_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('episode_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('adapter_results', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('boundaries', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('agreement_scores', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('segments', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('total_cost', sa.Float(), nullable=True),
    sa.Column('config', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('retry_count', sa.Integer(), nullable=False),
    sa.Column('triggered_by', sa.String(length=36), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['episode_id'], ['episodes.id'], ),
    sa.ForeignKeyConstraint(['triggered_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ensemble_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ensemble_runs_episode_id'), ['episode_id'], unique=False)
        batch_op.create_index('ix_ensemble_runs_status', ['status'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('ensemble_runs', schema=None) as batch_op:
        batch_op.drop_index('ix_ensemble_runs_status')
        batch_op.drop_index(batch_op.f('ix_ensemble_runs_episode_id'))

    op.drop_table('ensemble_runs')
