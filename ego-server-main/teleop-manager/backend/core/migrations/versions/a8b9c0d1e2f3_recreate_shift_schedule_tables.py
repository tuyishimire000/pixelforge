"""recreate shift schedule tables

The original migration 74fa22ed2c04 dropped all shift tables when it was
first deployed, but was later edited to only drop operator_shifts.  Since
Alembic tracks by revision ID, the edit had no effect on production — the
tables remain missing.  This migration recreates them with the final
schema (including the category column that c5d6e7f8a9b0 originally added).

Revision ID: a8b9c0d1e2f3
Revises: d5e6f7a8b9c0
Create Date: 2026-03-25 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a8b9c0d1e2f3"
down_revision: Union[str, None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use raw SQL with IF NOT EXISTS so this is safe to run even if
    # a future deployment already recreated the tables manually.
    conn = op.get_bind()

    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS shift_templates (
            id VARCHAR(36) PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            category VARCHAR(20) NOT NULL DEFAULT 'teleop',
            is_active BOOLEAN NOT NULL DEFAULT true,
            created_by VARCHAR(36) NOT NULL REFERENCES users(id),
            created_at TIMESTAMPTZ DEFAULT now(),
            updated_at TIMESTAMPTZ DEFAULT now()
        )
    """))

    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS shift_template_entries (
            id VARCHAR(36) PRIMARY KEY,
            template_id VARCHAR(36) NOT NULL REFERENCES shift_templates(id) ON DELETE CASCADE,
            day_of_week INTEGER NOT NULL,
            shift_type VARCHAR(20) NOT NULL,
            operator_id VARCHAR(36) NOT NULL REFERENCES users(id),
            CONSTRAINT uq_template_day_shift_operator
                UNIQUE (template_id, day_of_week, shift_type, operator_id)
        )
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_shift_template_entries_template_id
        ON shift_template_entries (template_id)
    """))

    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS shift_assignments (
            id VARCHAR(36) PRIMARY KEY,
            date DATE NOT NULL,
            shift_type VARCHAR(20) NOT NULL,
            category VARCHAR(20) NOT NULL DEFAULT 'teleop',
            operator_id VARCHAR(36) NOT NULL REFERENCES users(id),
            source VARCHAR(20) NOT NULL DEFAULT 'manual',
            template_id VARCHAR(36) REFERENCES shift_templates(id),
            notes TEXT,
            created_by VARCHAR(36) NOT NULL REFERENCES users(id),
            created_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT uq_date_shift_operator_category
                UNIQUE (date, shift_type, operator_id, category)
        )
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_shift_assignments_date
        ON shift_assignments (date)
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_shift_assignments_operator_id
        ON shift_assignments (operator_id)
    """))

    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS shift_collection_links (
            id VARCHAR(36) PRIMARY KEY,
            shift_assignment_id VARCHAR(36) NOT NULL
                REFERENCES shift_assignments(id) ON DELETE CASCADE,
            collection_id VARCHAR(36) NOT NULL
                REFERENCES task_collections(id),
            assigned_by VARCHAR(36) NOT NULL REFERENCES users(id),
            assigned_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT uq_shift_collection
                UNIQUE (shift_assignment_id, collection_id)
        )
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_shift_collection_links_shift_assignment_id
        ON shift_collection_links (shift_assignment_id)
    """))

    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS shift_plans (
            id VARCHAR(36) PRIMARY KEY,
            date DATE NOT NULL,
            shift_type VARCHAR(20) NOT NULL,
            category VARCHAR(20) NOT NULL DEFAULT 'teleop',
            collection_id VARCHAR(36) NOT NULL REFERENCES task_collections(id),
            target_episodes INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            created_by VARCHAR(36) NOT NULL REFERENCES users(id),
            created_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT uq_shift_plan_date_type_collection_category
                UNIQUE (date, shift_type, collection_id, category)
        )
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_shift_plans_date
        ON shift_plans (date)
    """))

    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS shift_plan_operators (
            id VARCHAR(36) PRIMARY KEY,
            shift_plan_id VARCHAR(36) NOT NULL
                REFERENCES shift_plans(id) ON DELETE CASCADE,
            operator_id VARCHAR(36) NOT NULL REFERENCES users(id),
            assigned_by VARCHAR(36) NOT NULL REFERENCES users(id),
            assigned_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT uq_shift_plan_operator
                UNIQUE (shift_plan_id, operator_id)
        )
    """))
    conn.execute(sa.text("""
        CREATE INDEX IF NOT EXISTS ix_shift_plan_operators_shift_plan_id
        ON shift_plan_operators (shift_plan_id)
    """))


def downgrade() -> None:
    op.drop_table("shift_plan_operators")
    op.drop_table("shift_plans")
    op.drop_table("shift_collection_links")
    op.drop_table("shift_assignments")
    op.drop_table("shift_template_entries")
    op.drop_table("shift_templates")
