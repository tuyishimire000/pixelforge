"""SavedRobotConfig repository."""
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.saved_robot_config.model import SavedRobotConfig
from core.base.repository import BaseRepository


class SavedRobotConfigRepo(BaseRepository[SavedRobotConfig]):
    model = SavedRobotConfig

    @classmethod
    async def list_active_ordered(cls, db: AsyncSession) -> Sequence[SavedRobotConfig]:
        """List active robot configs ordered by name."""
        result = await db.execute(
            select(SavedRobotConfig)
            .where(SavedRobotConfig.is_active.is_(True))
            .order_by(SavedRobotConfig.name)
        )
        return result.scalars().all()
