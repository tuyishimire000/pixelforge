"""Ego dataset repository."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.base.repository import BaseRepository
from core.domains.ego_dataset.model import EgoDataset


class EgoDatasetRepo(BaseRepository[EgoDataset]):
    model = EgoDataset

    @classmethod
    async def list_paginated(
        cls,
        db: AsyncSession,
        *,
        facility_id: str | None = None,
        station_id: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[EgoDataset], int]:
        """Return a paginated list of ego datasets and total count."""
        base = select(EgoDataset)
        if facility_id:
            base = base.where(EgoDataset.facility_id == facility_id)
        if station_id:
            base = base.where(EgoDataset.station_id == station_id)
        if status:
            base = base.where(EgoDataset.status == status)

        total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        rows = (
            await db.execute(
                base.order_by(EgoDataset.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return list(rows), total

    @classmethod
    async def get_stats(cls, db: AsyncSession) -> dict:
        """Aggregate stats across all ego datasets."""
        result = await db.execute(
            select(
                func.count(EgoDataset.id),
                func.coalesce(func.sum(EgoDataset.episode_count), 0),
                func.coalesce(func.sum(EgoDataset.total_duration_s), 0.0),
                func.coalesce(func.sum(EgoDataset.total_size_bytes), 0),
            )
        )
        row = result.one()
        return {
            "total_datasets": row[0],
            "total_episodes": row[1],
            "total_duration_s": float(row[2]),
            "total_size_bytes": row[3],
        }
