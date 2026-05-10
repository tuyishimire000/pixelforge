"""ConfigChange repository."""
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.config_change.model import ConfigChange
from core.base.repository import BaseRepository


class ConfigChangeRepo(BaseRepository[ConfigChange]):
    model = ConfigChange

    @classmethod
    async def list_by_entity(
        cls,
        db: AsyncSession,
        entity_type: str,
        entity_id: str,
        limit: int = 50,
    ) -> Sequence[ConfigChange]:
        """List config changes for a specific entity, ordered by newest first."""
        result = await db.execute(
            select(ConfigChange)
            .where(
                ConfigChange.entity_type == entity_type,
                ConfigChange.entity_id == entity_id,
            )
            .order_by(ConfigChange.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()
