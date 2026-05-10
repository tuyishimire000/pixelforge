"""merge ingestion and annotation branches

Revision ID: 7426afef666e
Revises: b31246191435, fd3a04fc6756
Create Date: 2026-02-28 20:25:53.857975

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = '7426afef666e'
down_revision: Union[str, Sequence[str], None] = ('b31246191435', 'fd3a04fc6756')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
