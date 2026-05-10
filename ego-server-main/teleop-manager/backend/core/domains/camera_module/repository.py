"""CameraModule repository."""
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.camera_module.model import CameraModule
from core.base.repository import BaseRepository


class CameraModuleRepo(BaseRepository[CameraModule]):
    model = CameraModule

    @classmethod
    async def list_active_ordered(cls, db: AsyncSession) -> Sequence[CameraModule]:
        """List active camera modules ordered by manufacturer then name."""
        result = await db.execute(
            select(CameraModule)
            .where(CameraModule.is_active.is_(True))
            .order_by(CameraModule.manufacturer, CameraModule.name)
        )
        return result.scalars().all()

    @classmethod
    async def get_by_slug(cls, db: AsyncSession, slug: str) -> CameraModule | None:
        """Look up a camera module by slug."""
        result = await db.execute(
            select(CameraModule).where(CameraModule.slug == slug)
        )
        return result.scalar_one_or_none()
