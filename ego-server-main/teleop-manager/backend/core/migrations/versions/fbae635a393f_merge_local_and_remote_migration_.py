"""merge local and remote migration branches

Revision ID: fbae635a393f
Revises: 046c60cf4b2c, c4d5e6f7a8b9
Create Date: 2026-03-03 06:59:07.435616

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'fbae635a393f'
down_revision: Union[str, Sequence[str], None] = ('046c60cf4b2c', 'c4d5e6f7a8b9')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
