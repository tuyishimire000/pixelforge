"""partial unique index on episodes excluding discarded

Revision ID: cacfef7b4658
Revises: 2fd21082bf38
Create Date: 2026-02-10 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'cacfef7b4658'
down_revision: Union[str, Sequence[str], None] = '2fd21082bf38'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Replace the full unique constraint with a partial unique index.

    When an episode is discarded and a new recording fills the same
    (collection, index, station) slot, the old full constraint would
    be violated.  The partial index excludes discarded episodes so
    gap-filling works correctly.
    """
    op.drop_constraint("uq_episodes_collection_index_station", "episodes", type_="unique")
    op.execute("""
        CREATE UNIQUE INDEX uq_episodes_collection_index_station
        ON episodes (collection_id, episode_index, station_id)
        WHERE status != 'discarded'
    """)


def downgrade() -> None:
    """Restore the original full unique constraint."""
    op.execute("DROP INDEX IF EXISTS uq_episodes_collection_index_station")
    op.create_unique_constraint(
        "uq_episodes_collection_index_station",
        "episodes",
        ["collection_id", "episode_index", "station_id"],
    )
