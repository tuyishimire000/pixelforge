"""add shift category column

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-03-18 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c5d6e7f8a9b0"
down_revision: Union[str, None] = "b4c5d6e7f8a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add category column to shift_templates
    op.add_column("shift_templates", sa.Column("category", sa.String(20), nullable=False, server_default="teleop"))

    # Add category column to shift_assignments
    op.add_column("shift_assignments", sa.Column("category", sa.String(20), nullable=False, server_default="teleop"))

    # Add category column to shift_plans
    op.add_column("shift_plans", sa.Column("category", sa.String(20), nullable=False, server_default="teleop"))

    # Drop old unique constraints and recreate with category
    op.drop_constraint("uq_date_shift_operator", "shift_assignments", type_="unique")
    op.create_unique_constraint(
        "uq_date_shift_operator_category", "shift_assignments",
        ["date", "shift_type", "operator_id", "category"],
    )

    op.drop_constraint("uq_shift_plan_date_type_collection", "shift_plans", type_="unique")
    op.create_unique_constraint(
        "uq_shift_plan_date_type_collection_category", "shift_plans",
        ["date", "shift_type", "collection_id", "category"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_shift_plan_date_type_collection_category", "shift_plans", type_="unique")
    op.create_unique_constraint(
        "uq_shift_plan_date_type_collection", "shift_plans",
        ["date", "shift_type", "collection_id"],
    )

    op.drop_constraint("uq_date_shift_operator_category", "shift_assignments", type_="unique")
    op.create_unique_constraint(
        "uq_date_shift_operator", "shift_assignments",
        ["date", "shift_type", "operator_id"],
    )

    op.drop_column("shift_plans", "category")
    op.drop_column("shift_assignments", "category")
    op.drop_column("shift_templates", "category")
