"""add current_task_context to stations

Add current_task_context JSONB column to stations table so heartbeat
data surfaces the active task/collection the station is working on.

Revision ID: d5e6f7a8b9c0
Revises: 74fa22ed2c04
Create Date: 2026-03-23 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, Sequence[str]] = "74fa22ed2c04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("stations", sa.Column("current_task_context", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("stations", "current_task_context")
