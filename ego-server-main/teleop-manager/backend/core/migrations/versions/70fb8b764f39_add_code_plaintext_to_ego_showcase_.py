"""add code_plaintext to ego_showcase_access

Revision ID: 70fb8b764f39
Revises: c2d3e4f5a6b7
Create Date: 2026-03-21 20:07:51.603917

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '70fb8b764f39'
down_revision: Union[str, Sequence[str], None] = 'c2d3e4f5a6b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('ego_showcase_access', sa.Column('code_plaintext', sa.String(length=255), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('ego_showcase_access', 'code_plaintext')
