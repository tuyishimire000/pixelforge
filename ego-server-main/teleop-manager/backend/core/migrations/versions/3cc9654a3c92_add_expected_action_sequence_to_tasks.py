"""add expected_action_sequence to tasks

Revision ID: 3cc9654a3c92
Revises: b3c4d5e6f7a8
Create Date: 2026-02-16 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY

# revision identifiers, used by Alembic.
revision: str = "3cc9654a3c92"
down_revision: Union[str, None] = "b3c4d5e6f7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("expected_action_sequence", ARRAY(sa.Text), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "expected_action_sequence")
