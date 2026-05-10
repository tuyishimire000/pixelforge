"""add failure_reason to ego_episodes

Revision ID: c7e1d4f2a891
Revises: b5f7a3c9d012
Create Date: 2026-03-12 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c7e1d4f2a891"
down_revision: Union[str, None] = "b5f7a3c9d012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ego_episodes",
        sa.Column("failure_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ego_episodes", "failure_reason")
