"""Facility repository."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.facility.model import Facility
from core.domains.station.model import Station
from core.base.repository import BaseRepository


class FacilityRepo(BaseRepository[Facility]):
    model = Facility

    @classmethod
    async def get_with_station_count(cls, db: AsyncSession, facility_id: str) -> dict | None:
        """Return a facility dict with station_count, or None if not found."""
        count_sub = (
            select(func.count(Station.id))
            .where(Station.facility_id == Facility.id)
            .correlate(Facility)
            .scalar_subquery()
        )
        result = await db.execute(
            select(Facility, count_sub.label("station_count"))
            .where(Facility.id == facility_id)
        )
        row = result.one_or_none()
        if row is None:
            return None
        facility, station_count = row
        return {"facility": facility, "station_count": station_count or 0}

    @classmethod
    async def find_by_minio_endpoint(cls, db: AsyncSession, endpoint: str) -> Facility | None:
        """Find a facility whose internal or external endpoint matches."""
        result = await db.execute(
            select(Facility).where(
                (Facility.minio_internal_endpoint == endpoint)
                | (Facility.minio_external_endpoint == endpoint)
            )
        )
        return result.scalars().first()

    @classmethod
    async def list_with_station_counts(cls, db: AsyncSession) -> list[dict]:
        """Return all facilities with station counts."""
        count_sub = (
            select(func.count(Station.id))
            .where(Station.facility_id == Facility.id)
            .correlate(Facility)
            .scalar_subquery()
        )
        result = await db.execute(
            select(Facility, count_sub.label("station_count"))
            .order_by(Facility.created_at.desc())
        )
        return [
            {"facility": facility, "station_count": count or 0}
            for facility, count in result.all()
        ]
