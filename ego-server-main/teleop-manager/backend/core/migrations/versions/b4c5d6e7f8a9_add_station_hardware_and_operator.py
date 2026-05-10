"""add station connected hardware and current operator

Add connected_hardware and current_operator JSONB columns to stations
table so heartbeat data surfaces hardware connectivity and active operator.

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-03-18 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b4c5d6e7f8a9"
down_revision: Union[str, Sequence[str]] = "a3b4c5d6e7f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("stations", sa.Column("connected_hardware", postgresql.JSONB(), nullable=True))
    op.add_column("stations", sa.Column("current_operator", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("stations", "current_operator")
    op.drop_column("stations", "connected_hardware")
