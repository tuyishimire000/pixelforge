"""add app_version and dora_session to stations

Add app_version (String) and dora_session (JSONB) columns to stations
table for fleet version tracking and Dora dataflow state in heartbeats.

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-03-25 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, Sequence[str]] = "a8b9c0d1e2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # These columns may already exist — the original d5e6f7a8b9c0 added all
    # three columns in one migration before being split. Use raw SQL to be safe.
    conn = op.get_bind()
    conn.execute(sa.text(
        "ALTER TABLE stations ADD COLUMN IF NOT EXISTS app_version VARCHAR(50)"
    ))
    conn.execute(sa.text(
        "ALTER TABLE stations ADD COLUMN IF NOT EXISTS dora_session JSONB"
    ))


def downgrade() -> None:
    op.drop_column("stations", "dora_session")
    op.drop_column("stations", "app_version")
