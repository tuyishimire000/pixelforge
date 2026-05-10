"""create cloud_sync_status enum type and convert column

The original migration (f0a1b2c3d4e5) added cloud_sync_status as
VARCHAR(50), but the SQLAlchemy model uses Enum(..., name="cloud_sync_status")
which causes asyncpg to cast values as ::cloud_sync_status.  This migration
creates the native PostgreSQL enum type and converts the column.

Revision ID: a2c3d4e5f6b8
Revises: fd289c5d6f77
Create Date: 2026-03-19 19:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a2c3d4e5f6b8"
down_revision: Union[str, None] = "fd289c5d6f77"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create the enum type
    cloud_sync_enum = sa.Enum(
        "local_only", "syncing", "synced", "failed", "direct",
        name="cloud_sync_status",
    )
    cloud_sync_enum.create(op.get_bind(), checkfirst=True)

    # 2. Drop the server default before type conversion (PG can't auto-cast it)
    op.alter_column(
        "dataset_uploads",
        "cloud_sync_status",
        server_default=None,
    )

    # 3. Convert the column from VARCHAR to the native enum
    op.execute(
        """
        ALTER TABLE dataset_uploads
        ALTER COLUMN cloud_sync_status TYPE cloud_sync_status
        USING cloud_sync_status::cloud_sync_status
        """
    )

    # 4. Re-apply the server default
    op.alter_column(
        "dataset_uploads",
        "cloud_sync_status",
        server_default="direct",
    )


def downgrade() -> None:
    # Convert back to VARCHAR(50)
    op.execute(
        """
        ALTER TABLE dataset_uploads
        ALTER COLUMN cloud_sync_status TYPE VARCHAR(50)
        USING cloud_sync_status::text
        """
    )
    op.alter_column(
        "dataset_uploads",
        "cloud_sync_status",
        server_default="direct",
    )

    # Drop the enum type
    sa.Enum(name="cloud_sync_status").drop(op.get_bind(), checkfirst=True)
