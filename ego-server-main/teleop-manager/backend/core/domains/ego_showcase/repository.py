"""Ego showcase access repository."""

from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.base.repository import BaseRepository
from core.domains.ego_showcase.model import EgoShowcaseAccess


class EgoShowcaseAccessRepo(BaseRepository[EgoShowcaseAccess]):
    model = EgoShowcaseAccess

    @classmethod
    async def get_by_code_hash(
        cls, db: AsyncSession, code_hash: str
    ) -> EgoShowcaseAccess | None:
        """Look up an access record by SHA-256 code hash."""
        result = await db.execute(
            select(EgoShowcaseAccess).where(EgoShowcaseAccess.code_hash == code_hash)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_active(cls, db: AsyncSession) -> Sequence[EgoShowcaseAccess]:
        """List all active (non-expired) access records."""
        now = datetime.now(timezone.utc)
        result = await db.execute(
            select(EgoShowcaseAccess)
            .where(EgoShowcaseAccess.is_active.is_(True))
            .where(
                (EgoShowcaseAccess.expires_at.is_(None))
                | (EgoShowcaseAccess.expires_at > now)
            )
            .order_by(EgoShowcaseAccess.created_at.desc())
        )
        return result.scalars().all()

    @classmethod
    async def list_all(cls, db: AsyncSession) -> Sequence[EgoShowcaseAccess]:
        """List all access records (including inactive/expired)."""
        result = await db.execute(
            select(EgoShowcaseAccess)
            .order_by(EgoShowcaseAccess.created_at.desc())
        )
        return result.scalars().all()

    @classmethod
    async def touch_last_used(cls, db: AsyncSession, access_id: str) -> None:
        """Update last_used_at timestamp."""
        access = await cls.get(db, access_id)
        if access:
            access.last_used_at = datetime.now(timezone.utc)
            await db.flush()
