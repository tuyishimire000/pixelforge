"""merge session_metadata and performance_indexes branches

Revision ID: 046c60cf4b2c
Revises: b2c3d4e5f6a1, b4e5f6a7c8d9
Create Date: 2026-03-03 06:44:48.364484

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = '046c60cf4b2c'
down_revision: Union[str, Sequence[str], None] = ('b2c3d4e5f6a1', 'b4e5f6a7c8d9')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
