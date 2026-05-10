"""add_saved_robot_configs_table

Revision ID: d4b9e3f6a012
Revises: c3a8d2f5e901
Create Date: 2026-02-12 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


# revision identifiers, used by Alembic.
revision: str = 'd4b9e3f6a012'
down_revision: Union[str, None] = 'c3a8d2f5e901'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'saved_robot_configs',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('config', JSONB(), nullable=False),
        sa.Column('created_by', sa.String(36), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_saved_robot_configs_name', 'saved_robot_configs', ['name'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_saved_robot_configs_name', table_name='saved_robot_configs')
    op.drop_table('saved_robot_configs')
