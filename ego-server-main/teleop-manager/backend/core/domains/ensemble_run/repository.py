"""EnsembleRun repository."""
from datetime import datetime
from typing import Sequence

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.ensemble_run.model import EnsembleRun
from core.base.repository import BaseRepository


class EnsembleRunRepo(BaseRepository[EnsembleRun]):
    model = EnsembleRun

    @classmethod
    async def list_by_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> Sequence[EnsembleRun]:
        """List all ensemble runs for an episode, ordered by created_at DESC."""
        result = await db.execute(
            select(EnsembleRun)
            .where(EnsembleRun.episode_id == episode_id)
            .order_by(desc(EnsembleRun.created_at))
        )
        return result.scalars().all()

    @classmethod
    async def list_pending(cls, db: AsyncSession) -> Sequence[EnsembleRun]:
        """List ensemble runs with pending status."""
        result = await db.execute(
            select(EnsembleRun).where(EnsembleRun.status == "pending")
        )
        return result.scalars().all()

    @classmethod
    async def list_filtered(
        cls,
        db: AsyncSession,
        *,
        status: str | None = None,
        episode_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[EnsembleRun]:
        """List ensemble runs with optional status/episode filter and pagination."""
        stmt = select(EnsembleRun).order_by(desc(EnsembleRun.created_at))
        if status:
            stmt = stmt.where(EnsembleRun.status == status)
        if episode_id:
            stmt = stmt.where(EnsembleRun.episode_id == episode_id)
        stmt = stmt.limit(limit).offset(offset)
        result = await db.execute(stmt)
        return result.scalars().all()

    @classmethod
    async def list_by_status(
        cls,
        db: AsyncSession,
        status: str,
        *,
        since: datetime | None = None,
    ) -> Sequence[EnsembleRun]:
        """List ensemble runs by status with optional since filter."""
        stmt = select(EnsembleRun).where(EnsembleRun.status == status)
        if since:
            stmt = stmt.where(EnsembleRun.created_at >= since)
        result = await db.execute(stmt)
        return result.scalars().all()

    @classmethod
    async def get_status_counts(cls, db: AsyncSession) -> dict[str, int]:
        """Get count of runs grouped by status."""
        result = await db.execute(
            select(EnsembleRun.status, func.count(EnsembleRun.id))
            .group_by(EnsembleRun.status)
        )
        return {row[0]: row[1] for row in result.all()}

    @classmethod
    async def get_latest_failed_for_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> EnsembleRun | None:
        """Get the most recent failed run for an episode."""
        result = await db.execute(
            select(EnsembleRun)
            .where(
                EnsembleRun.episode_id == episode_id,
                EnsembleRun.status == "failed",
            )
            .order_by(desc(EnsembleRun.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()
