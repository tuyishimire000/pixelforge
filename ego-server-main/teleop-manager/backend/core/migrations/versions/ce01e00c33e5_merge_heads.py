"""merge_heads

Revision ID: ce01e00c33e5
Revises: e5f7a2b3c401, f8a3b5c7d902
Create Date: 2026-02-12 18:47:00.793505

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'ce01e00c33e5'
down_revision: Union[str, Sequence[str], None] = ('e5f7a2b3c401', 'f8a3b5c7d902')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
