"""extend_model_schema_phase14

Revision ID: 01820830b417
Revises: a2b3c4d5e6f7
Create Date: 2026-02-15 01:51:09.530647

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '01820830b417'
down_revision: Union[str, Sequence[str], None] = 'a2b3c4d5e6f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add rich metadata columns to models table."""
    with op.batch_alter_table('models', schema=None) as batch_op:
        batch_op.add_column(sa.Column('description', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('checkpoint_source', sa.String(length=20), server_default='minio', nullable=False))
        batch_op.add_column(sa.Column('hf_repo_id', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('hf_revision', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('checkpoint_sha256', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('checkpoint_size_bytes', sa.BigInteger(), nullable=True))
        batch_op.add_column(sa.Column('tags', postgresql.ARRAY(sa.Text()), nullable=True))
        batch_op.add_column(sa.Column('input_shape', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
        batch_op.add_column(sa.Column('output_shape', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
        batch_op.add_column(sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False))


def downgrade() -> None:
    """Remove rich metadata columns from models table."""
    with op.batch_alter_table('models', schema=None) as batch_op:
        batch_op.drop_column('is_active')
        batch_op.drop_column('output_shape')
        batch_op.drop_column('input_shape')
        batch_op.drop_column('tags')
        batch_op.drop_column('checkpoint_size_bytes')
        batch_op.drop_column('checkpoint_sha256')
        batch_op.drop_column('hf_revision')
        batch_op.drop_column('hf_repo_id')
        batch_op.drop_column('checkpoint_source')
        batch_op.drop_column('description')
