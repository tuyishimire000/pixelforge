"""add_unique_constraint_qc_result_episode_id

Revision ID: ab1b4cdf1495
Revises: b7e3d1a4c902
Create Date: 2026-02-12 15:53:21.604234

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'ab1b4cdf1495'
down_revision: Union[str, Sequence[str], None] = 'b7e3d1a4c902'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add unique constraint on episode_id in qc_results table to prevent duplicate QC results."""
    # Add unique constraint on episode_id
    op.create_unique_constraint(
        'uq_qc_results_episode_id',
        'qc_results',
        ['episode_id']
    )


def downgrade() -> None:
    """Drop unique constraint on episode_id in qc_results table."""
    # Drop unique constraint on episode_id
    op.drop_constraint(
        'uq_qc_results_episode_id',
        'qc_results',
        type_='unique'
    )
