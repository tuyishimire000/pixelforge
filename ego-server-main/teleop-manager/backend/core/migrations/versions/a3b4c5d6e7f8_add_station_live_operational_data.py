"""add station live operational data

Add recording_status, upload_queue_depth, and gpu_live_stats columns
to stations table so heartbeat data is accessible via the API.

Revision ID: a3b4c5d6e7f8
Revises: e1a2b3c4d5f6, f2a3b4c5d6e7
Create Date: 2026-03-18 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a3b4c5d6e7f8"
down_revision: Union[str, Sequence[str]] = ("e1a2b3c4d5f6", "f2a3b4c5d6e7")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("stations", sa.Column("recording_status", postgresql.JSONB(), nullable=True))
    op.add_column("stations", sa.Column("upload_queue_depth", sa.Integer(), nullable=True))
    op.add_column("stations", sa.Column("gpu_live_stats", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("stations", "gpu_live_stats")
    op.drop_column("stations", "upload_queue_depth")
    op.drop_column("stations", "recording_status")
