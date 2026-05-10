"""TaskCollection repository."""
from typing import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.collection.model import TaskCollection
from core.models import Episode
from core.base.repository import BaseRepository


class CollectionRepo(BaseRepository[TaskCollection]):
    model = TaskCollection
    SENTINEL_NAMES = ("__qc_reviewers__", "__annotators__", "__reassigned__")

    @classmethod
    def _not_sentinel(cls):
        """Filter clause excluding sentinel collections."""
        return or_(TaskCollection.name.is_(None), ~TaskCollection.name.in_(cls.SENTINEL_NAMES))

    @classmethod
    async def list_active(
        cls, db: AsyncSession, include_archived: bool = False
    ) -> Sequence[TaskCollection]:
        """List collections, excluding archived and sentinel by default."""
        query = select(TaskCollection).where(cls._not_sentinel())
        if not include_archived:
            query = query.where(TaskCollection.is_archived == False)  # noqa: E712
        return (await db.execute(query)).scalars().all()

    @classmethod
    async def list_for_operator(
        cls,
        db: AsyncSession,
        operator_id: str,
        include_archived: bool = False,
    ) -> Sequence[TaskCollection]:
        """List collections assigned to a specific operator (by assigned_operator_id).

        Excludes sentinel __qc_reviewers__ collections.
        """
        query = select(TaskCollection).where(
            TaskCollection.assigned_operator_id == operator_id,
            cls._not_sentinel(),
        )
        if not include_archived:
            query = query.where(TaskCollection.is_archived == False)  # noqa: E712
        return (await db.execute(query)).scalars().all()

    @classmethod
    async def list_non_cancelled_for_task(
        cls, db: AsyncSession, task_id: str
    ) -> Sequence[TaskCollection]:
        """List non-cancelled, non-archived collection IDs for a task."""
        result = await db.execute(
            select(TaskCollection.id)
            .where(
                TaskCollection.task_id == task_id,
                TaskCollection.status != "cancelled",
                TaskCollection.is_archived.is_(False),
            )
        )
        return [row[0] for row in result.all()]

    @classmethod
    async def get_top_in_progress(
        cls, db: AsyncSession, limit: int = 5
    ) -> Sequence[TaskCollection]:
        """Return the top N in-progress collections for dashboard display."""
        result = await db.execute(
            select(TaskCollection)
            .where(TaskCollection.status == "in_progress")
            .order_by(TaskCollection.updated_at.desc())
            .limit(limit)
        )
        return result.scalars().all()

    @classmethod
    async def list_with_task_for_ids(
        cls,
        db: AsyncSession,
        collection_ids: list[str],
        exclude_archived: bool = True,
    ) -> list:
        """Return collections joined with their Task for given IDs.

        Returns raw rows of (TaskCollection, task_name, task_description,
        setup_notes, objects_list, expected_action_sequence, robot_config).
        Excludes __qc_reviewers__ sentinel collections.
        """
        from core.models import Task

        query = (
            select(
                TaskCollection,
                Task.name.label("task_name"),
                Task.description.label("task_description"),
                Task.setup_notes,
                Task.objects_list,
                Task.expected_action_sequence,
                Task.robot_config,
            )
            .join(Task, Task.id == TaskCollection.task_id)
            .where(TaskCollection.id.in_(collection_ids))
            .where(cls._not_sentinel())
            .order_by(TaskCollection.created_at.desc())
        )
        if exclude_archived:
            query = query.where(TaskCollection.is_archived.is_(False))
        result = await db.execute(query)
        return result.all()

    @classmethod
    async def count_all(cls, db: AsyncSession) -> int:
        """Count all collections (including archived)."""
        return (await db.execute(
            select(func.count(TaskCollection.id))
        )).scalar() or 0

    @classmethod
    async def count_non_archived(cls, db: AsyncSession) -> int:
        """Count non-archived collections."""
        return (await db.execute(
            select(func.count(TaskCollection.id))
            .where(TaskCollection.is_archived.is_(False))
        )).scalar() or 0

    @classmethod
    async def count_in_progress(cls, db: AsyncSession) -> int:
        """Count non-archived in-progress collections."""
        return (await db.execute(
            select(func.count(TaskCollection.id))
            .where(TaskCollection.status == "in_progress")
            .where(TaskCollection.is_archived.is_(False))
        )).scalar() or 0

    @classmethod
    async def get_top_in_progress_with_task(
        cls, db: AsyncSession, limit: int = 5
    ) -> list:
        """Return top in-progress collections joined with Task and episode counts.

        Returns raw rows with: id, name, task_id, completed_episodes,
        target_episodes, task_name.
        """
        from core.models import Task

        ep_counts_sq = (
            select(
                Episode.collection_id,
                func.count(Episode.id).label("ep_count"),
            )
            .where(Episode.status == "completed")
            .group_by(Episode.collection_id)
            .subquery()
        )
        query = (
            select(
                TaskCollection.id,
                TaskCollection.name,
                TaskCollection.task_id,
                func.coalesce(ep_counts_sq.c.ep_count, 0).label("completed_episodes"),
                TaskCollection.target_episodes,
                Task.name.label("task_name"),
            )
            .join(Task, Task.id == TaskCollection.task_id)
            .outerjoin(ep_counts_sq, ep_counts_sq.c.collection_id == TaskCollection.id)
            .where(TaskCollection.status == "in_progress")
            .where(TaskCollection.is_archived.is_(False))
            .where(Task.is_archived.is_(False))
            .order_by(TaskCollection.created_at.desc())
            .limit(limit)
        )
        result = await db.execute(query)
        return result.all()

    @classmethod
    async def get_recently_completed_with_task(
        cls, db: AsyncSession, limit: int = 10
    ) -> list:
        """Return recently completed collections joined with Task and episode counts.

        Returns raw rows with: id, name, task_id, updated_at,
        completed_episodes, target_episodes, task_name.
        """
        from core.models import Task

        ep_counts_sq = (
            select(
                Episode.collection_id,
                func.count(Episode.id).label("ep_count"),
            )
            .where(Episode.status == "completed")
            .group_by(Episode.collection_id)
            .subquery()
        )
        query = (
            select(
                TaskCollection.id,
                TaskCollection.name,
                TaskCollection.task_id,
                TaskCollection.updated_at,
                func.coalesce(ep_counts_sq.c.ep_count, 0).label("completed_episodes"),
                TaskCollection.target_episodes,
                Task.name.label("task_name"),
            )
            .join(Task, Task.id == TaskCollection.task_id)
            .outerjoin(ep_counts_sq, ep_counts_sq.c.collection_id == TaskCollection.id)
            .where(TaskCollection.status == "completed")
            .where(TaskCollection.is_archived.is_(False))
            .where(Task.is_archived.is_(False))
            .order_by(TaskCollection.updated_at.desc())
            .limit(limit)
        )
        result = await db.execute(query)
        return result.all()

    @classmethod
    async def count_recently_completed(
        cls, db: AsyncSession, since: "datetime"
    ) -> int:
        """Count collections completed since a given timestamp."""
        return (await db.execute(
            select(func.count(TaskCollection.id))
            .where(TaskCollection.status == "completed")
            .where(TaskCollection.updated_at >= since)
        )).scalar() or 0

    @classmethod
    async def list_recent_non_draft(
        cls, db: AsyncSession, limit: int = 20
    ) -> Sequence[TaskCollection]:
        """Return recently created collections excluding draft status."""
        result = await db.execute(
            select(TaskCollection)
            .where(TaskCollection.status != "draft")
            .order_by(TaskCollection.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()

    @classmethod
    async def hydrate_episode_counts(
        cls, db: AsyncSession, collections: Sequence[TaskCollection]
    ) -> None:
        """Override completed_episodes on each collection with the live COUNT from episodes."""
        if not collections:
            return
        ids = [c.id for c in collections]
        result = await db.execute(
            select(
                Episode.collection_id,
                func.count(Episode.id).label("ep_count"),
            )
            .where(Episode.collection_id.in_(ids))
            .where(Episode.status == "completed")
            .group_by(Episode.collection_id)
        )
        counts = {row.collection_id: row.ep_count for row in result.all()}
        for c in collections:
            c.completed_episodes = counts.get(c.id, 0)

    @classmethod
    async def count_all_episodes(cls, db: AsyncSession, collection_id: str) -> int:
        """Count all episodes in a collection (including discarded)."""
        result = await db.execute(
            select(func.count(Episode.id)).where(
                Episode.collection_id == collection_id
            )
        )
        return result.scalar() or 0

    @classmethod
    async def get_sentinel(
        cls, db: AsyncSession, task_id: str, sentinel_name: str = "__qc_reviewers__"
    ) -> TaskCollection | None:
        """Find the sentinel collection for a QC task."""
        result = await db.execute(
            select(TaskCollection).where(
                TaskCollection.task_id == task_id,
                TaskCollection.name == sentinel_name,
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_sentinel_id(
        cls, db: AsyncSession, task_id: str, sentinel_name: str = "__qc_reviewers__"
    ) -> str | None:
        """Find the sentinel collection ID for a QC task."""
        result = await db.execute(
            select(TaskCollection.id).where(
                TaskCollection.task_id == task_id,
                TaskCollection.name == sentinel_name,
            ).limit(1)
        )
        return result.scalar_one_or_none()
