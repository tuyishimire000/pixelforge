"""annotation unique version constraint and updated_at

Revision ID: fd3a04fc6756
Revises: 571bb1b841cd
Create Date: 2026-02-20 03:38:20.374769

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'fd3a04fc6756'
down_revision: Union[str, Sequence[str], None] = '571bb1b841cd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add unique constraint and updated_at to annotations."""
    op.add_column(
        'annotations',
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    # Backfill updated_at from created_at for existing rows
    op.execute("UPDATE annotations SET updated_at = created_at WHERE updated_at IS NULL")

    op.create_unique_constraint(
        'uq_annotation_episode_version',
        'annotations',
        ['episode_id', 'version'],
    )


def downgrade() -> None:
    """Remove unique constraint and updated_at from annotations."""
    op.drop_constraint('uq_annotation_episode_version', 'annotations', type_='unique')
    op.drop_column('annotations', 'updated_at')
