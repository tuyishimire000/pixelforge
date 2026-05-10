"""add facility model and facility_id

Revision ID: a1b2c3d4e5f6
Revises:
Create Date: 2026-03-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f0a1b2c3d4e5"
down_revision: Union[str, None] = "7426afef666e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Default facility ID for backfill
DEFAULT_FACILITY_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    # 1. Create facilities table
    op.create_table(
        "facilities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("tailscale_ip", sa.String(45), nullable=True),
        sa.Column("minio_internal_endpoint", sa.Text(), nullable=False),
        sa.Column("minio_external_endpoint", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # 2. Seed default facility
    op.execute(
        f"""
        INSERT INTO facilities (id, name, minio_internal_endpoint, minio_external_endpoint)
        VALUES (
            '{DEFAULT_FACILITY_ID}',
            'Default Facility',
            'http://localhost:9000',
            'http://localhost:9000'
        )
        """
    )

    # 3. Add facility_id to stations (nullable first, backfill, then keep nullable for flexibility)
    op.add_column("stations", sa.Column("facility_id", sa.String(36), nullable=True))
    op.create_index("ix_stations_facility_id", "stations", ["facility_id"])
    op.create_foreign_key("fk_stations_facility_id", "stations", "facilities", ["facility_id"], ["id"])

    # 4. Add facility_id to dataset_uploads
    op.add_column("dataset_uploads", sa.Column("facility_id", sa.String(36), nullable=True))
    op.create_index("ix_dataset_uploads_facility_id", "dataset_uploads", ["facility_id"])
    op.create_foreign_key("fk_dataset_uploads_facility_id", "dataset_uploads", "facilities", ["facility_id"], ["id"])

    # 5. Add cloud sync columns to dataset_uploads
    op.add_column("dataset_uploads", sa.Column("cloud_sync_status", sa.String(50), server_default="local_only", nullable=False))
    op.add_column("dataset_uploads", sa.Column("cloud_sync_error", sa.Text(), nullable=True))
    op.add_column("dataset_uploads", sa.Column("cloud_synced_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("dataset_uploads", "cloud_synced_at")
    op.drop_column("dataset_uploads", "cloud_sync_error")
    op.drop_column("dataset_uploads", "cloud_sync_status")

    op.drop_constraint("fk_dataset_uploads_facility_id", "dataset_uploads", type_="foreignkey")
    op.drop_index("ix_dataset_uploads_facility_id", "dataset_uploads")
    op.drop_column("dataset_uploads", "facility_id")

    op.drop_constraint("fk_stations_facility_id", "stations", type_="foreignkey")
    op.drop_index("ix_stations_facility_id", "stations")
    op.drop_column("stations", "facility_id")

    op.drop_table("facilities")
