"""add discarded qc status and backfill

Revision ID: a2b3c4d5e6f7
Revises: 1b4ea1426edc
Create Date: 2026-02-14 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = '1b4ea1426edc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add 'discarded' to qc_status enum, backfill QC results & completed_episodes."""
    # 1. Add 'discarded' value to the qc_status enum type.
    #    PostgreSQL requires new enum values to be committed before use,
    #    so we commit here and start a new transaction for the backfill.
    op.execute("ALTER TYPE qc_status ADD VALUE IF NOT EXISTS 'discarded'")
    op.execute("COMMIT")

    # 2. Backfill: ALL QC results for discarded episodes → discarded
    #    An episode may have been completed (got needs_review/approved QC)
    #    and then discarded later — those QC results need updating too.
    op.execute("""
        UPDATE qc_results
        SET status = 'discarded'
        WHERE episode_id IN (
            SELECT id FROM episodes WHERE status = 'discarded'
        )
        AND status != 'discarded'
    """)

    # 3. Delete orphaned QC assignments for now-discarded QC results
    op.execute("""
        DELETE FROM qc_assignments
        WHERE qc_result_id IN (
            SELECT id FROM qc_results WHERE status = 'discarded'
        )
    """)

    # 4. Backfill completed_episodes counter on task_collections
    op.execute("""
        UPDATE task_collections tc
        SET completed_episodes = (
            SELECT COUNT(*)
            FROM episodes e
            WHERE e.collection_id = tc.id
              AND e.status = 'completed'
        )
    """)


def downgrade() -> None:
    """Revert discarded QC results back to rejected.

    Note: PostgreSQL enum values cannot be removed, so qc_status will
    still contain 'discarded' after downgrade, but no rows will use it.
    """
    op.execute("""
        UPDATE qc_results
        SET status = 'rejected'
        WHERE status = 'discarded'
    """)
