"""add performance indexes

Revision ID: b4e5f6a7c8d9
Revises: a1b2c3d4e5f0
Create Date: 2026-03-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b4e5f6a7c8d9'
down_revision: Union[str, Sequence[str], None] = ('a1b2c3d4e5f0', 'f8a3b5c7d902', 'fd3a04fc6756')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add indexes to frequently filtered columns for query performance."""
    # annotations
    op.create_index(op.f('ix_annotations_status'), 'annotations', ['status'])

    # annotation_assignments
    op.create_index(op.f('ix_annotation_assignments_status'), 'annotation_assignments', ['status'])

    # task_collections
    op.create_index(op.f('ix_task_collections_status'), 'task_collections', ['status'])
    op.create_index(op.f('ix_task_collections_assigned_operator_id'), 'task_collections', ['assigned_operator_id'])
    op.create_index(op.f('ix_task_collections_assigned_station_id'), 'task_collections', ['assigned_station_id'])
    op.create_index(op.f('ix_task_collections_is_archived'), 'task_collections', ['is_archived'])

    # episodes
    op.create_index(op.f('ix_episodes_operator_id'), 'episodes', ['operator_id'])
    op.create_index(op.f('ix_episodes_status'), 'episodes', ['status'])

    # stations
    op.create_index(op.f('ix_stations_status'), 'stations', ['status'])
    op.create_index(op.f('ix_stations_approval_status'), 'stations', ['approval_status'])

    # tasks
    op.create_index(op.f('ix_tasks_is_archived'), 'tasks', ['is_archived'])

    # trials
    op.create_index(op.f('ix_trials_collection_id'), 'trials', ['collection_id'])
    op.create_index(op.f('ix_trials_episode_id'), 'trials', ['episode_id'])
    op.create_index(op.f('ix_trials_station_id'), 'trials', ['station_id'])
    op.create_index(op.f('ix_trials_operator_id'), 'trials', ['operator_id'])
    op.create_index(op.f('ix_trials_model_id'), 'trials', ['model_id'])

    # dataset_uploads
    op.create_index(op.f('ix_dataset_uploads_station_id'), 'dataset_uploads', ['station_id'])
    op.create_index(op.f('ix_dataset_uploads_status'), 'dataset_uploads', ['status'])

    # qc_results
    op.create_index(op.f('ix_qc_results_status'), 'qc_results', ['status'])
    op.create_index(op.f('ix_qc_results_reviewer_id'), 'qc_results', ['reviewer_id'])

    # users
    op.create_index(op.f('ix_users_role'), 'users', ['role'])
    op.create_index(op.f('ix_users_approval_status'), 'users', ['approval_status'])


def downgrade() -> None:
    """Remove performance indexes."""
    op.drop_index(op.f('ix_users_approval_status'), table_name='users')
    op.drop_index(op.f('ix_users_role'), table_name='users')
    op.drop_index(op.f('ix_qc_results_reviewer_id'), table_name='qc_results')
    op.drop_index(op.f('ix_qc_results_status'), table_name='qc_results')
    op.drop_index(op.f('ix_dataset_uploads_status'), table_name='dataset_uploads')
    op.drop_index(op.f('ix_dataset_uploads_station_id'), table_name='dataset_uploads')
    op.drop_index(op.f('ix_trials_model_id'), table_name='trials')
    op.drop_index(op.f('ix_trials_operator_id'), table_name='trials')
    op.drop_index(op.f('ix_trials_station_id'), table_name='trials')
    op.drop_index(op.f('ix_trials_episode_id'), table_name='trials')
    op.drop_index(op.f('ix_trials_collection_id'), table_name='trials')
    op.drop_index(op.f('ix_tasks_is_archived'), table_name='tasks')
    op.drop_index(op.f('ix_stations_approval_status'), table_name='stations')
    op.drop_index(op.f('ix_stations_status'), table_name='stations')
    op.drop_index(op.f('ix_episodes_status'), table_name='episodes')
    op.drop_index(op.f('ix_episodes_operator_id'), table_name='episodes')
    op.drop_index(op.f('ix_task_collections_is_archived'), table_name='task_collections')
    op.drop_index(op.f('ix_task_collections_assigned_station_id'), table_name='task_collections')
    op.drop_index(op.f('ix_task_collections_assigned_operator_id'), table_name='task_collections')
    op.drop_index(op.f('ix_task_collections_status'), table_name='task_collections')
    op.drop_index(op.f('ix_annotation_assignments_status'), table_name='annotation_assignments')
    op.drop_index(op.f('ix_annotations_status'), table_name='annotations')
