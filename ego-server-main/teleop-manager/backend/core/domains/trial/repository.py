"""Trial repository."""
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.trial.model import Trial
from core.base.repository import BaseRepository


class TrialRepo(BaseRepository[Trial]):
    model = Trial

    @classmethod
    async def list_by_collection(
        cls, db: AsyncSession, collection_id: str
    ) -> Sequence[Trial]:
        """List all trials for a given collection."""
        result = await db.execute(
            select(Trial).where(Trial.collection_id == collection_id)
        )
        return result.scalars().all()

    @classmethod
    async def count_by_collection(cls, db: AsyncSession, collection_id: str) -> int:
        """Count trials in a collection (guard for permanent delete)."""
        result = await db.execute(
            select(func.count(Trial.id)).where(
                Trial.collection_id == collection_id
            )
        )
        return result.scalar() or 0
