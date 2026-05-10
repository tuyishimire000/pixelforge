"""Station and StationEvent repositories."""
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.station.model import Station, StationEvent
from core.base.repository import BaseRepository


class StationRepo(BaseRepository[Station]):
    model = Station

    @classmethod
    async def list_active(
        cls, db: AsyncSession, *, include_archived: bool = False
    ) -> Sequence[Station]:
        """List stations, excluding archived by default."""
        query = select(Station)
        if not include_archived:
            query = query.where(Station.is_archived == False)  # noqa: E712
        result = await db.execute(query)
        return result.scalars().all()

    @classmethod
    async def get_by_public_key(
        cls, db: AsyncSession, fingerprint: str
    ) -> Station | None:
        """Look up a station by its hardware fingerprint."""
        result = await db.execute(
            select(Station).where(Station.hardware_fingerprint == fingerprint)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_health_rows(cls, db: AsyncSession) -> list:
        """Return raw rows of (status, last_heartbeat, approval_status) for dashboard health widget."""
        result = await db.execute(
            select(Station.status, Station.last_heartbeat, Station.approval_status)
            .where(Station.is_archived == False)  # noqa: E712
        )
        return result.all()

    @classmethod
    async def count_total(cls, db: AsyncSession) -> int:
        """Count all non-archived stations."""
        return (await db.execute(
            select(func.count(Station.id)).where(Station.is_archived == False)  # noqa: E712
        )).scalar() or 0

    @classmethod
    async def count_active(cls, db: AsyncSession) -> int:
        """Count active non-archived stations."""
        return (await db.execute(
            select(func.count(Station.id)).where(
                Station.status == "active",
                Station.is_archived == False,  # noqa: E712
            )
        )).scalar() or 0

    @classmethod
    async def list_recently_registered(
        cls, db: AsyncSession, limit: int = 20
    ) -> Sequence[Station]:
        """List recently registered stations for activity feed."""
        result = await db.execute(
            select(Station)
            .where(Station.registered_at.isnot(None), Station.is_archived == False)  # noqa: E712
            .order_by(Station.registered_at.desc())
            .limit(limit)
        )
        return result.scalars().all()


class StationEventRepo(BaseRepository[StationEvent]):
    model = StationEvent

    @classmethod
    async def list_for_station(
        cls,
        db: AsyncSession,
        station_id: str,
        *,
        event_type: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Sequence[StationEvent]:
        """List events for a station with optional type filter and pagination."""
        query = (
            select(StationEvent)
            .where(StationEvent.station_id == station_id)
            .order_by(StationEvent.created_at.desc())
        )
        if event_type:
            query = query.where(StationEvent.event_type == event_type)
        query = query.offset(offset).limit(limit)
        result = await db.execute(query)
        return result.scalars().all()
