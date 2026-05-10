"""add annotation vocabulary and assignment tables

Revision ID: a1331a6e48a2
Revises: 3cc9654a3c92
Create Date: 2026-02-17 02:25:50.949300

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a1331a6e48a2'
down_revision: Union[str, Sequence[str], None] = '3cc9654a3c92'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('vocabularies',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('labels', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('groups', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_by', sa.String(length=36), nullable=True),
    sa.Column('is_archived', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('task_vocabularies',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('task_id', sa.String(length=36), nullable=False),
    sa.Column('vocabulary_id', sa.String(length=36), nullable=False),
    sa.Column('extra_labels', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ),
    sa.ForeignKeyConstraint(['vocabulary_id'], ['vocabularies.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('task_id', 'vocabulary_id', name='uq_task_vocabulary')
    )
    with op.batch_alter_table('task_vocabularies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_task_vocabularies_task_id'), ['task_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_task_vocabularies_vocabulary_id'), ['vocabulary_id'], unique=False)

    op.create_table('annotations',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('episode_id', sa.String(length=36), nullable=False),
    sa.Column('vocabulary_id', sa.String(length=36), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False, server_default='draft'),
    sa.Column('segments', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('source', sa.String(length=50), nullable=False),
    sa.Column('created_by', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['episode_id'], ['episodes.id'], ),
    sa.ForeignKeyConstraint(['vocabulary_id'], ['vocabularies.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('annotations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_annotations_episode_id'), ['episode_id'], unique=False)
        batch_op.create_index('ix_annotations_episode_version', ['episode_id', 'version'], unique=False)

    op.create_table('annotation_assignments',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('episode_id', sa.String(length=36), nullable=False),
    sa.Column('task_id', sa.String(length=36), nullable=False),
    sa.Column('annotator_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False, server_default='assigned'),
    sa.Column('rejection_notes', sa.Text(), nullable=True),
    sa.Column('assigned_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('assigned_by', sa.String(length=36), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['annotator_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['assigned_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['episode_id'], ['episodes.id'], ),
    sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('annotation_assignments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_annotation_assignments_annotator_id'), ['annotator_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_annotation_assignments_episode_id'), ['episode_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_annotation_assignments_task_id'), ['task_id'], unique=False)
        batch_op.create_index('uq_annotation_assignment_episode_active', ['episode_id'], unique=True, postgresql_where=sa.text("status NOT IN ('verified', 'rejected')"))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('annotation_assignments', schema=None) as batch_op:
        batch_op.drop_index('uq_annotation_assignment_episode_active', postgresql_where=sa.text("status NOT IN ('verified', 'rejected')"))
        batch_op.drop_index(batch_op.f('ix_annotation_assignments_task_id'))
        batch_op.drop_index(batch_op.f('ix_annotation_assignments_episode_id'))
        batch_op.drop_index(batch_op.f('ix_annotation_assignments_annotator_id'))

    op.drop_table('annotation_assignments')
    with op.batch_alter_table('annotations', schema=None) as batch_op:
        batch_op.drop_index('ix_annotations_episode_version')
        batch_op.drop_index(batch_op.f('ix_annotations_episode_id'))

    op.drop_table('annotations')
    with op.batch_alter_table('task_vocabularies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_task_vocabularies_vocabulary_id'))
        batch_op.drop_index(batch_op.f('ix_task_vocabularies_task_id'))

    op.drop_table('task_vocabularies')
    op.drop_table('vocabularies')
