"""add demo_video_url to tasks

Revision ID: c4d5e6f7a8b9
Revises: 7426afef666e, 8d4c80e1bfe6, b3c4d5e6f7a8, b4e5f6a7c8d9, ce01e00c33e5
Create Date: 2026-03-03 06:30:00.000000+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, Sequence[str], None] = (
    "7426afef666e",
    "8d4c80e1bfe6",
    "b3c4d5e6f7a8",
    "b4e5f6a7c8d9",
    "ce01e00c33e5",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("demo_video_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "demo_video_url")
