"""add_camera_modules_table

Revision ID: c3a8d2f5e901
Revises: ab1b4cdf1495
Create Date: 2026-02-12 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3a8d2f5e901'
down_revision: Union[str, None] = 'ab1b4cdf1495'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'camera_modules',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('slug', sa.String(100), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('manufacturer', sa.String(255), nullable=False),
        sa.Column('camera_type', sa.String(50), nullable=False),
        sa.Column('default_width', sa.Integer(), nullable=False),
        sa.Column('default_height', sa.Integer(), nullable=False),
        sa.Column('default_fps', sa.Integer(), nullable=False),
        sa.Column('default_jpeg_quality', sa.Integer(), server_default='85', nullable=False),
        sa.Column('max_width', sa.Integer(), nullable=True),
        sa.Column('max_height', sa.Integer(), nullable=True),
        sa.Column('max_fps', sa.Integer(), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_camera_modules_slug', 'camera_modules', ['slug'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_camera_modules_slug', table_name='camera_modules')
    op.drop_table('camera_modules')
