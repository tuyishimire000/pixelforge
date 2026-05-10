"""rename auto_passed to needs_review

Revision ID: a1b2c3d4e5f6
Revises: a1b2c3d4e501
Create Date: 2026-02-12 23:40:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "a1b2c3d4e501"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE qc_status RENAME VALUE 'auto_passed' TO 'needs_review'")


def downgrade() -> None:
    op.execute("ALTER TYPE qc_status RENAME VALUE 'needs_review' TO 'auto_passed'")
