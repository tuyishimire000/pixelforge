"""add session_id to episodes

Revision ID: a4b5c6d7e8f9
Revises: 70fb8b764f39
Create Date: 2026-03-22 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4b5c6d7e8f9"
down_revision: Union[str, None] = "70fb8b764f39"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("episodes", sa.Column("session_id", sa.String(36), nullable=True))
    op.create_index("ix_episodes_session_id", "episodes", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_episodes_session_id", "episodes")
    op.drop_column("episodes", "session_id")
