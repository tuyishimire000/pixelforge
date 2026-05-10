"""QcAssignment repository."""
from typing import Sequence

from sqlalchemy import delete as sa_delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.qc.model import QcAssignment
from core.models import TaskCollection
from core.models import Task
from core.base.repository import BaseRepository


class QcAssignmentRepo(BaseRepository[QcAssignment]):
    model = QcAssignment

    @classmethod
    async def list_for_collection(
        cls, db: AsyncSession, collection_id: str
    ) -> Sequence[QcAssignment]:
        """List all QC assignments for a collection."""
        result = await db.execute(
            select(QcAssignment).where(
                QcAssignment.collection_id == collection_id
            )
        )
        return result.scalars().all()

    @classmethod
    async def list_for_user(
        cls, db: AsyncSession, user_id: str
    ) -> Sequence[QcAssignment]:
        """List all QC assignments for a reviewer."""
        result = await db.execute(
            select(QcAssignment).where(QcAssignment.reviewer_id == user_id)
        )
        return result.scalars().all()

    @classmethod
    async def get_reviewer_stats(
        cls, db: AsyncSession, collection_id: str
    ) -> dict[str, dict[str, int]]:
        """Get per-reviewer assignment stats for a collection.

        Returns {reviewer_id: {"assigned": N, "reviewed": N}}.
        """
        result = await db.execute(
            select(
                QcAssignment.reviewer_id,
                func.count(QcAssignment.id),
                func.count(QcAssignment.id).filter(QcAssignment.status == "reviewed"),
            )
            .where(QcAssignment.collection_id == collection_id)
            .group_by(QcAssignment.reviewer_id)
        )
        return {
            row[0]: {"assigned": row[1], "reviewed": row[2]}
            for row in result.all()
        }

    @classmethod
    async def list_with_context_for_user(
        cls,
        db: AsyncSession,
        user_id: str,
        collection_id: str | None = None,
    ) -> list:
        """List QC assignments with full context for a user.

        Returns rows of (QcAssignment, QcResult, Episode, TaskCollection, Task).
        """
        from core.models import QcResult
        from core.models import Episode

        query = (
            select(QcAssignment, QcResult, Episode, TaskCollection, Task)
            .join(QcResult, QcAssignment.qc_result_id == QcResult.id)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, QcAssignment.collection_id == TaskCollection.id)
            .join(Task, TaskCollection.task_id == Task.id)
            .where(QcAssignment.reviewer_id == user_id)
        )
        if collection_id:
            query = query.where(QcAssignment.collection_id == collection_id)
        result = await db.execute(query)
        return result.all()

    @classmethod
    async def delete_by_qc_result_id(
        cls, db: AsyncSession, qc_result_id: str
    ) -> int:
        """Delete all assignments for a QC result. Returns deleted row count."""
        result = await db.execute(
            sa_delete(QcAssignment).where(
                QcAssignment.qc_result_id == qc_result_id
            )
        )
        return result.rowcount

    @classmethod
    async def get_dashboard_summary(cls, db: AsyncSession, reviewer_id: str) -> list:
        """QC assignment summary grouped by collection for the operator dashboard.

        Returns raw rows with columns:
        collection_id, collection_name, task_name, total_assigned, reviewed_count, pending_count.
        """
        query = (
            select(
                TaskCollection.id.label("collection_id"),
                TaskCollection.name.label("collection_name"),
                Task.name.label("task_name"),
                func.count(QcAssignment.id).label("total_assigned"),
                func.count(QcAssignment.id).filter(QcAssignment.status == "reviewed").label("reviewed_count"),
                func.count(QcAssignment.id).filter(QcAssignment.status == "pending").label("pending_count"),
            )
            .join(TaskCollection, QcAssignment.collection_id == TaskCollection.id)
            .join(Task, TaskCollection.task_id == Task.id)
            .where(QcAssignment.reviewer_id == reviewer_id)
            .group_by(TaskCollection.id, TaskCollection.name, Task.name)
        )
        result = await db.execute(query)
        return result.all()
