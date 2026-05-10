"""DatasetEpisode repository — ledger CRUD + bulk operations."""
from typing import Sequence

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.dataset_episode.model import DatasetEpisode
from core.base.repository import BaseRepository


class DatasetEpisodeRepo(BaseRepository[DatasetEpisode]):
    model = DatasetEpisode

    @classmethod
    async def list_by_dataset(
        cls, db: AsyncSession, dataset_id: str
    ) -> Sequence[DatasetEpisode]:
        """List all ledger entries for a dataset, ordered by index."""
        result = await db.execute(
            select(DatasetEpisode)
            .where(DatasetEpisode.dataset_id == dataset_id)
            .order_by(DatasetEpisode.dataset_index)
        )
        return result.scalars().all()

    @classmethod
    async def delete_by_episode_ids(
        cls, db: AsyncSession, dataset_id: str, episode_ids: list[str]
    ) -> int:
        """Delete ledger rows for specific episodes. Returns count deleted."""
        if not episode_ids:
            return 0
        result = await db.execute(
            delete(DatasetEpisode).where(
                DatasetEpisode.dataset_id == dataset_id,
                DatasetEpisode.episode_id.in_(episode_ids),
            )
        )
        await db.flush()
        return result.rowcount

    @classmethod
    async def mark_all_unsynced(cls, db: AsyncSession, dataset_id: str) -> None:
        """Reset sync flags for all rows (needed after re-index)."""
        await db.execute(
            update(DatasetEpisode)
            .where(DatasetEpisode.dataset_id == dataset_id)
            .values(parquet_synced=False, videos_synced=False)
        )
        await db.flush()

    @classmethod
    async def mark_synced(
        cls,
        db: AsyncSession,
        ids: list[str],
        *,
        parquet: bool = False,
        videos: bool = False,
    ) -> None:
        """Mark specific ledger rows as synced."""
        if not ids:
            return
        values: dict = {}
        if parquet:
            values["parquet_synced"] = True
        if videos:
            values["videos_synced"] = True
        if values:
            await db.execute(
                update(DatasetEpisode)
                .where(DatasetEpisode.id.in_(ids))
                .values(**values)
            )
            await db.flush()

    @classmethod
    async def reassign_indices(
        cls, db: AsyncSession, dataset_id: str
    ) -> list[DatasetEpisode]:
        """Reassign contiguous 0..N-1 indices. Returns updated rows."""
        rows = list(await cls.list_by_dataset(db, dataset_id))
        for i, row in enumerate(rows):
            row.dataset_index = i
        await db.flush()
        return rows
