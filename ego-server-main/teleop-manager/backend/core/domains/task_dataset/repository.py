"""TaskDataset repository."""
from typing import Sequence

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.task_dataset.model import TaskDataset
from core.base.repository import BaseRepository


class TaskDatasetRepo(BaseRepository[TaskDataset]):
    model = TaskDataset

    @classmethod
    async def list_by_task(
        cls, db: AsyncSession, task_id: str
    ) -> Sequence[TaskDataset]:
        """List all datasets for a task."""
        result = await db.execute(
            select(TaskDataset).where(TaskDataset.task_id == task_id)
        )
        return result.scalars().all()

    @classmethod
    async def get_latest_by_task(
        cls, db: AsyncSession, task_id: str
    ) -> TaskDataset | None:
        """Return the most recent TaskDataset for a task."""
        result = await db.execute(
            select(TaskDataset)
            .where(TaskDataset.task_id == task_id)
            .order_by(desc(TaskDataset.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_building_by_task(
        cls, db: AsyncSession, task_id: str
    ) -> TaskDataset | None:
        """Return a TaskDataset in 'building' status for a task, or None."""
        result = await db.execute(
            select(TaskDataset)
            .where(TaskDataset.task_id == task_id, TaskDataset.status == "building")
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_live_by_task(
        cls, db: AsyncSession, task_id: str
    ) -> TaskDataset | None:
        """Return the most recent TaskDataset for a task, or None.

        Returns any status — failed datasets are reused on re-trigger
        rather than creating duplicates.
        """
        result = await db.execute(
            select(TaskDataset)
            .where(TaskDataset.task_id == task_id)
            .order_by(desc(TaskDataset.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_by_status(
        cls, db: AsyncSession, status: str, limit: int = 5
    ) -> Sequence[TaskDataset]:
        """List task datasets by status, ordered oldest first."""
        result = await db.execute(
            select(TaskDataset)
            .where(TaskDataset.status == status)
            .order_by(TaskDataset.created_at.asc())
            .limit(limit)
        )
        return result.scalars().all()

    @classmethod
    async def claim_queued(
        cls, db: AsyncSession, limit: int = 1
    ) -> Sequence[TaskDataset]:
        """Atomically claim queued datasets using SELECT FOR UPDATE SKIP LOCKED."""
        result = await db.execute(
            select(TaskDataset)
            .where(TaskDataset.status == "queued")
            .order_by(TaskDataset.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = result.scalars().all()
        for td in rows:
            td.status = "building"
        return rows

    @classmethod
    async def list_showcase_ready(cls, db: AsyncSession) -> Sequence[TaskDataset]:
        """List datasets marked for showcase with status 'ready'."""
        result = await db.execute(
            select(TaskDataset)
            .where(
                TaskDataset.is_showcase.is_(True),
                TaskDataset.status == "ready",
            )
            .order_by(TaskDataset.created_at.desc())
        )
        return result.scalars().all()
