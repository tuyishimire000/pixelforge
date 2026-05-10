"""Task and Model repositories."""
from typing import Any, Sequence

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import TaskCollection
from core.models import CollectionOperator
from core.models import Episode
from core.models import Station
from core.domains.task.model import Task, Model
from core.domains.collection.repository import CollectionRepo
from core.models import QcResult
from core.base.repository import BaseRepository


class TaskRepo(BaseRepository[Task]):
    model = Task

    @classmethod
    async def list_active(
        cls, db: AsyncSession, include_archived: bool = False
    ) -> Sequence[Task]:
        """List tasks, excluding archived by default (soft-delete aware)."""
        query = select(Task)
        if not include_archived:
            query = query.where(Task.is_archived == False)  # noqa: E712
        return (await db.execute(query)).scalars().all()

    @classmethod
    async def count_active(cls, db: AsyncSession) -> int:
        """Count non-archived tasks."""
        return (await db.execute(
            select(func.count(Task.id)).where(Task.is_archived.is_(False))
        )).scalar() or 0

    @classmethod
    async def get_stats(cls, db: AsyncSession, task_id: str) -> dict[str, Any]:
        """Complex multi-join aggregation for task statistics.

        Returns a dict with keys: collections (list), coll_ids (list[str]),
        episode_stats (tuple), qc_counts (dict), operators (int), stations (int).
        """
        # Get collections for this task (exclude sentinel reviewer collections and archived)
        coll_q = select(TaskCollection).where(
            TaskCollection.task_id == task_id,
            TaskCollection.is_archived.is_(False),
            CollectionRepo._not_sentinel(),
        )
        coll_result = await db.execute(coll_q)
        collections = coll_result.scalars().all()
        coll_ids = [c.id for c in collections]

        if not coll_ids:
            return {
                "collections": collections,
                "coll_ids": coll_ids,
                "episode_stats": None,
                "qc_counts": {},
                "operators": 0,
                "stations": 0,
            }

        # Episode counts + duration
        ep_result = await db.execute(
            select(
                func.count(Episode.id).filter(Episode.status == "completed"),
                func.count(Episode.id).filter(Episode.status == "discarded"),
                func.coalesce(func.sum(Episode.duration_secs), 0.0),
            )
            .where(Episode.collection_id.in_(coll_ids))
        )
        episode_stats = ep_result.one()

        # QC stats
        qc_result = await db.execute(
            select(QcResult.status, func.count())
            .join(Episode, Episode.id == QcResult.episode_id)
            .where(Episode.collection_id.in_(coll_ids))
            .group_by(QcResult.status)
        )
        qc_counts: dict[str, int] = {}
        for qc_status, count in qc_result.all():
            qc_counts[qc_status] = count

        # Unique operators
        op_result = await db.execute(
            select(func.count(distinct(CollectionOperator.operator_id)))
            .where(CollectionOperator.collection_id.in_(coll_ids))
        )
        operators = op_result.scalar() or 0

        # Unique stations
        st_result = await db.execute(
            select(func.count(distinct(Episode.station_id)))
            .where(Episode.collection_id.in_(coll_ids))
            .where(Episode.station_id.is_not(None))
        )
        stations = st_result.scalar() or 0

        return {
            "collections": collections,
            "coll_ids": coll_ids,
            "episode_stats": episode_stats,
            "qc_counts": qc_counts,
            "operators": operators,
            "stations": stations,
        }

    @classmethod
    async def get_eval_criteria_for_collection(
        cls, db: AsyncSession, collection_id: str
    ) -> dict | None:
        """Look up eval_criteria for the task owning a collection.

        Path: collection_id -> TaskCollection.task_id -> Task.eval_criteria
        """
        result = await db.execute(
            select(Task.eval_criteria)
            .join(TaskCollection, TaskCollection.task_id == Task.id)
            .where(TaskCollection.id == collection_id)
        )
        row = result.scalar_one_or_none()
        return row if isinstance(row, dict) else None


class ModelRepo(BaseRepository[Model]):
    model = Model

    @classmethod
    async def list_for_station(
        cls, db: AsyncSession, station_id: str
    ) -> tuple[Station | None, list[Model]]:
        """List active models filtered by VRAM compatibility with a station.

        Returns (station, compatible_models). Station is None if not found.
        """
        station_result = await db.execute(
            select(Station).where(Station.id == station_id)
        )
        station = station_result.scalar_one_or_none()
        if station is None:
            return None, []

        gpu_info = station.gpu_info or {}
        has_gpu = gpu_info.get("available", False)
        station_vram = gpu_info.get("vram_total_mb", 0) if has_gpu else 0

        models_result = await db.execute(
            select(Model).where(Model.is_active.is_(True))
        )
        all_models = models_result.scalars().all()

        compatible = [
            m for m in all_models
            if m.min_vram_mb is None or (has_gpu and m.min_vram_mb <= station_vram)
        ]
        return station, compatible

    @classmethod
    async def list_active(
        cls, db: AsyncSession, include_inactive: bool = False
    ) -> Sequence[Model]:
        """List models, excluding inactive by default (soft-delete aware)."""
        query = select(Model)
        if not include_inactive:
            query = query.where(Model.is_active == True)  # noqa: E712
        return (await db.execute(query)).scalars().all()
