"""Ingestion job repository."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.base.repository import BaseRepository
from core.domains.ingestion.model import IngestionJob


class IngestionJobRepo(BaseRepository[IngestionJob]):
    model = IngestionJob

    @classmethod
    async def list_paginated(
        cls,
        db: AsyncSession,
        user_id: str,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[IngestionJob], int]:
        """Return a paginated list of ingestion jobs for a user and the total count."""
        total_q = select(func.count()).select_from(IngestionJob).where(IngestionJob.user_id == user_id)
        total = (await db.execute(total_q)).scalar_one()

        rows_q = (
            select(IngestionJob)
            .where(IngestionJob.user_id == user_id)
            .order_by(IngestionJob.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await db.execute(rows_q)).scalars().all()
        return list(rows), total
