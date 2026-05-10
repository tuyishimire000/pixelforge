"""Annotation and AnnotationAssignment repositories."""
from typing import Any, Sequence

from sqlalchemy import desc, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.annotation.model import Annotation, AnnotationAssignment
from core.models import TaskCollection
from core.models import Episode
from core.models import Task
from core.models import User
from core.base.repository import BaseRepository


class AnnotationRepo(BaseRepository[Annotation]):
    model = Annotation

    @classmethod
    async def list_by_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> Sequence[Annotation]:
        """List all annotations for an episode."""
        result = await db.execute(
            select(Annotation).where(Annotation.episode_id == episode_id)
        )
        return result.scalars().all()

    @classmethod
    async def list_by_episode_ordered(
        cls, db: AsyncSession, episode_id: str
    ) -> Sequence[Annotation]:
        """List all annotation versions for an episode, ordered by version DESC."""
        result = await db.execute(
            select(Annotation)
            .where(Annotation.episode_id == episode_id)
            .order_by(desc(Annotation.version))
        )
        return result.scalars().all()

    @classmethod
    async def list_by_vocabulary(
        cls, db: AsyncSession, vocabulary_id: str
    ) -> Sequence[Annotation]:
        """List all annotations using a specific vocabulary."""
        result = await db.execute(
            select(Annotation).where(Annotation.vocabulary_id == vocabulary_id)
        )
        return result.scalars().all()

    @classmethod
    async def get_draft_for_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> Annotation | None:
        """Get existing draft annotation for an episode."""
        result = await db.execute(
            select(Annotation).where(
                Annotation.episode_id == episode_id,
                Annotation.status == "draft",
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_latest_for_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> Annotation | None:
        """Get the latest annotation version for an episode."""
        result = await db.execute(
            select(Annotation)
            .where(Annotation.episode_id == episode_id)
            .order_by(desc(Annotation.version))
            .limit(1)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_max_version(
        cls, db: AsyncSession, episode_id: str
    ) -> int | None:
        """Get the maximum version number for annotations on an episode."""
        result = await db.execute(
            select(func.max(Annotation.version)).where(
                Annotation.episode_id == episode_id
            )
        )
        return result.scalar()

    @classmethod
    async def get_by_version(
        cls, db: AsyncSession, episode_id: str, version: int
    ) -> Annotation | None:
        """Get a specific annotation version for an episode."""
        result = await db.execute(
            select(Annotation).where(
                Annotation.episode_id == episode_id,
                Annotation.version == version,
            )
        )
        return result.scalar_one_or_none()


class AnnotationAssignmentRepo(BaseRepository[AnnotationAssignment]):
    model = AnnotationAssignment

    @classmethod
    async def list_by_task(
        cls, db: AsyncSession, task_id: str
    ) -> Sequence[AnnotationAssignment]:
        """List all annotation assignments for a task."""
        result = await db.execute(
            select(AnnotationAssignment).where(
                AnnotationAssignment.task_id == task_id
            )
        )
        return result.scalars().all()

    @classmethod
    async def list_by_user(
        cls, db: AsyncSession, user_id: str
    ) -> Sequence[AnnotationAssignment]:
        """List all annotation assignments for an annotator."""
        result = await db.execute(
            select(AnnotationAssignment).where(
                AnnotationAssignment.annotator_id == user_id
            )
        )
        return result.scalars().all()

    @classmethod
    async def get_with_episode(
        cls, db: AsyncSession, assignment_id: str
    ) -> dict[str, Any] | None:
        """Join with Episode for enriched response.

        Returns dict with ``assignment`` and ``episode`` keys, or None.
        """
        result = await db.execute(
            select(AnnotationAssignment, Episode)
            .join(Episode, AnnotationAssignment.episode_id == Episode.id)
            .where(AnnotationAssignment.id == assignment_id)
        )
        row = result.one_or_none()
        if row is None:
            return None
        assignment, episode = row.tuple()
        return {"assignment": assignment, "episode": episode}

    @classmethod
    async def count_active_for_annotator(
        cls, db: AsyncSession, annotator_id: str
    ) -> int:
        """Count non-terminal (not verified/rejected) assignments for an annotator."""
        result = await db.execute(
            select(func.count(AnnotationAssignment.id)).where(
                AnnotationAssignment.annotator_id == annotator_id,
                AnnotationAssignment.status.notin_(("verified", "rejected")),
            )
        )
        return result.scalar() or 0

    @classmethod
    async def get_active_for_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> AnnotationAssignment | None:
        """Get active (non-terminal) assignment for an episode, if any."""
        result = await db.execute(
            select(AnnotationAssignment).where(
                AnnotationAssignment.episode_id == episode_id,
                AnnotationAssignment.status.notin_(("verified", "rejected")),
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_active_for_episodes(
        cls, db: AsyncSession, episode_ids: list[str]
    ) -> Sequence[AnnotationAssignment]:
        """Get all active (non-terminal) assignments for a batch of episodes."""
        if not episode_ids:
            return []
        result = await db.execute(
            select(AnnotationAssignment).where(
                AnnotationAssignment.episode_id.in_(episode_ids),
                AnnotationAssignment.status.notin_(("verified", "rejected")),
            )
        )
        return result.scalars().all()

    @classmethod
    async def list_filtered(
        cls,
        db: AsyncSession,
        *,
        task_id: str | None = None,
        annotator_id: str | None = None,
        status: str | None = None,
        page: int = 1,
        per_page: int = 50,
    ) -> Sequence[AnnotationAssignment]:
        """List assignments with optional filters and pagination."""
        query = select(AnnotationAssignment)
        if task_id:
            query = query.where(AnnotationAssignment.task_id == task_id)
        if annotator_id:
            query = query.where(AnnotationAssignment.annotator_id == annotator_id)
        if status:
            query = query.where(AnnotationAssignment.status == status)
        query = query.order_by(AnnotationAssignment.assigned_at.desc())
        query = query.offset((page - 1) * per_page).limit(per_page)
        result = await db.execute(query)
        return result.scalars().all()

    @classmethod
    async def get_queue_for_annotator(
        cls, db: AsyncSession, user_id: str
    ) -> list[tuple]:
        """Get annotator queue with 4-way join (Assignment, Episode, Task, Collection).

        Returns rows of (AnnotationAssignment, Episode, Task, TaskCollection)
        for non-verified assignments, ordered by assigned_at ASC.
        """
        result = await db.execute(
            select(AnnotationAssignment, Episode, Task, TaskCollection)
            .join(Episode, AnnotationAssignment.episode_id == Episode.id)
            .join(Task, AnnotationAssignment.task_id == Task.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .where(
                AnnotationAssignment.annotator_id == user_id,
                AnnotationAssignment.status.notin_(("verified",)),
            )
            .order_by(AnnotationAssignment.assigned_at.asc())
        )
        return result.all()

    @classmethod
    async def count_verified_for_user_task(
        cls, db: AsyncSession, user_id: str, task_id: str
    ) -> int:
        """Count verified assignments for a user in a specific task."""
        result = await db.execute(
            select(func.count(AnnotationAssignment.id)).where(
                AnnotationAssignment.annotator_id == user_id,
                AnnotationAssignment.task_id == task_id,
                AnnotationAssignment.status == "verified",
            )
        )
        return result.scalar() or 0

    @classmethod
    async def get_next_for_annotator(
        cls, db: AsyncSession, user_id: str, task_id: str
    ) -> AnnotationAssignment | None:
        """Get the next unfinished assignment for an annotator in a task."""
        result = await db.execute(
            select(AnnotationAssignment)
            .where(
                AnnotationAssignment.annotator_id == user_id,
                AnnotationAssignment.task_id == task_id,
                AnnotationAssignment.status.in_(("assigned", "in_progress", "rejected")),
            )
            .order_by(AnnotationAssignment.assigned_at.asc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_distinct_annotator_ids(cls, db: AsyncSession) -> list[str]:
        """Get all distinct annotator IDs that have assignments."""
        result = await db.execute(
            select(distinct(AnnotationAssignment.annotator_id))
        )
        return [r[0] for r in result.all()]

    @classmethod
    async def get_status_counts_for_annotator(
        cls, db: AsyncSession, annotator_id: str
    ) -> dict[str, int]:
        """Get assignment counts by status for a specific annotator."""
        result = await db.execute(
            select(AnnotationAssignment.status, func.count(AnnotationAssignment.id))
            .where(AnnotationAssignment.annotator_id == annotator_id)
            .group_by(AnnotationAssignment.status)
        )
        return {row[0]: row[1] for row in result.all()}

    @classmethod
    async def get_avg_turnaround_for_annotator(
        cls, db: AsyncSession, annotator_id: str
    ) -> float | None:
        """Get average turnaround time in seconds (assigned_at -> submitted_at)."""
        result = await db.execute(
            select(
                func.avg(
                    func.extract("epoch", AnnotationAssignment.submitted_at)
                    - func.extract("epoch", AnnotationAssignment.assigned_at)
                )
            ).where(
                AnnotationAssignment.annotator_id == annotator_id,
                AnnotationAssignment.submitted_at.isnot(None),
            )
        )
        return result.scalar()

    @classmethod
    async def get_review_queue(cls, db: AsyncSession) -> list[tuple]:
        """Get submitted assignments with Episode and Task join for manager review.

        Returns rows of (AnnotationAssignment, Episode, Task)
        ordered by submitted_at ASC.
        """
        result = await db.execute(
            select(AnnotationAssignment, Episode, Task)
            .join(Episode, AnnotationAssignment.episode_id == Episode.id)
            .join(Task, AnnotationAssignment.task_id == Task.id)
            .where(AnnotationAssignment.status == "submitted")
            .order_by(AnnotationAssignment.submitted_at.asc())
        )
        return result.all()

    @classmethod
    async def get_users_by_ids(
        cls, db: AsyncSession, user_ids: list[str]
    ) -> dict[str, str]:
        """Get user display names by IDs. Returns {user_id: display_name_or_email}."""
        result = await db.execute(
            select(User.id, User.display_name, User.email).where(
                User.id.in_(user_ids)
            )
        )
        return {r.id: r.display_name or r.email for r in result.all()}
