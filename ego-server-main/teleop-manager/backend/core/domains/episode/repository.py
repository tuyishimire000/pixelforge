"""Episode repository."""
from datetime import datetime, timedelta, timezone
from typing import Sequence

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.episode.model import Episode
from core.base.repository import BaseRepository


class EpisodeRepo(BaseRepository[Episode]):
    model = Episode

    @classmethod
    async def list_by_collection(
        cls, db: AsyncSession, collection_id: str
    ) -> Sequence[Episode]:
        """List all episodes for a given collection."""
        result = await db.execute(
            select(Episode).where(Episode.collection_id == collection_id)
        )
        return result.scalars().all()

    @classmethod
    async def next_episode_index(cls, db: AsyncSession, collection_id: str) -> int:
        """Return the next available episode_index for a collection (max + 1, or 0 if empty)."""
        result = await db.execute(
            select(func.max(Episode.episode_index))
            .where(Episode.collection_id == collection_id)
            .where(Episode.status != "discarded")
        )
        max_idx = result.scalar()
        return (max_idx + 1) if max_idx is not None else 0

    @classmethod
    async def count_completed(cls, db: AsyncSession, collection_id: str) -> int:
        """Count completed episodes in a collection."""
        result = await db.execute(
            select(func.count(Episode.id))
            .where(Episode.collection_id == collection_id)
            .where(Episode.status == "completed")
        )
        return result.scalar() or 0

    @classmethod
    async def count_by_status(
        cls, db: AsyncSession, collection_ids: list[str]
    ) -> dict:
        """Status breakdown grouped by collection.

        Returns ``{collection_id: {status: count, ...}, ...}``.
        """
        result = await db.execute(
            select(
                Episode.collection_id,
                Episode.status,
                func.count(Episode.id),
            )
            .where(Episode.collection_id.in_(collection_ids))
            .group_by(Episode.collection_id, Episode.status)
        )
        breakdown: dict[str, dict[str, int]] = {}
        for coll_id, status, cnt in result.all():
            breakdown.setdefault(coll_id, {})[status] = cnt
        return breakdown

    @classmethod
    async def get_weekly_count(cls, db: AsyncSession) -> int:
        """Count episodes created in the last 7 days (dashboard stat)."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        result = await db.execute(
            select(func.count(Episode.id)).where(Episode.created_at >= cutoff)
        )
        return result.scalar() or 0

    @classmethod
    async def check_natural_key_exists(
        cls,
        db: AsyncSession,
        collection_id: str,
        episode_index: int,
        station_id: str,
    ) -> bool:
        """Idempotency check: does a non-discarded episode with this natural key exist?"""
        result = await db.execute(
            select(func.count(Episode.id)).where(
                and_(
                    Episode.collection_id == collection_id,
                    Episode.episode_index == episode_index,
                    Episode.station_id == station_id,
                    Episode.status != "discarded",
                )
            )
        )
        return (result.scalar() or 0) > 0

    @classmethod
    async def find_by_natural_key(
        cls,
        db: AsyncSession,
        collection_id: str,
        episode_index: int,
        station_id: str,
    ) -> "Episode | None":
        """Find a non-discarded episode by natural key, or return None."""
        result = await db.execute(
            select(Episode).where(
                Episode.collection_id == collection_id,
                Episode.episode_index == episode_index,
                Episode.station_id == station_id,
                Episode.status != "discarded",
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_completed_with_uploads(
        cls,
        db: AsyncSession,
        collection_ids: list[str],
        qc_filter: str = "none",
    ) -> list:
        """List completed episodes joined with completed/verified uploads.

        Optionally filter by QC status. Returns (Episode, DatasetUpload) tuples
        ordered by collection and episode index.
        """
        from core.models import DatasetUpload, QcResult

        query = (
            select(Episode, DatasetUpload)
            .join(DatasetUpload, DatasetUpload.episode_id == Episode.id)
            .where(
                Episode.collection_id.in_(collection_ids),
                Episode.status == "completed",
                DatasetUpload.status.in_(["completed", "verified"]),
            )
            .order_by(Episode.collection_id, Episode.episode_index)
        )

        if qc_filter == "approved_only":
            query = query.join(QcResult, QcResult.episode_id == Episode.id).where(
                QcResult.status == "approved"
            )
        elif qc_filter == "passed":
            query = query.join(QcResult, QcResult.episode_id == Episode.id).where(
                QcResult.status.in_(["needs_review", "approved"])
            )

        result = await db.execute(query)
        return result.all()

    @classmethod
    async def list_recent(
        cls, db: AsyncSession, limit: int = 20
    ) -> Sequence[Episode]:
        """Return the most recently created episodes."""
        result = await db.execute(
            select(Episode).order_by(Episode.created_at.desc()).limit(limit)
        )
        return result.scalars().all()

    @classmethod
    async def count_for_collections(
        cls,
        db: AsyncSession,
        collection_ids: list[str],
        status: str | None = None,
        since: datetime | None = None,
    ) -> int:
        """Count episodes in the given collections with optional status and date filters."""
        query = select(func.count(Episode.id)).where(
            Episode.collection_id.in_(collection_ids)
        )
        if status is not None:
            query = query.where(Episode.status == status)
        if since is not None:
            query = query.where(Episode.created_at >= since)
        return (await db.execute(query)).scalar() or 0

    @classmethod
    async def avg_duration_for_collections(
        cls, db: AsyncSession, collection_ids: list[str]
    ) -> float:
        """Average duration of completed episodes in the given collections."""
        result = await db.execute(
            select(func.avg(Episode.duration_secs))
            .where(Episode.collection_id.in_(collection_ids))
            .where(Episode.status == "completed")
        )
        return float(result.scalar() or 0.0)

    @classmethod
    async def total_duration_for_collections(
        cls, db: AsyncSession, collection_ids: list[str]
    ) -> float:
        """Total duration of completed episodes in the given collections."""
        result = await db.execute(
            select(func.coalesce(func.sum(Episode.duration_secs), 0.0))
            .where(Episode.collection_id.in_(collection_ids))
            .where(Episode.status == "completed")
        )
        return float(result.scalar() or 0.0)

    @classmethod
    async def list_ids_for_collections(
        cls,
        db: AsyncSession,
        collection_ids: list[str],
        status: str | None = None,
    ) -> list[str]:
        """Return episode IDs for the given collections with optional status filter."""
        query = select(Episode.id).where(Episode.collection_id.in_(collection_ids))
        if status is not None:
            query = query.where(Episode.status == status)
        result = await db.execute(query)
        return [row[0] for row in result.all()]

    @classmethod
    async def list_for_collections(
        cls,
        db: AsyncSession,
        collection_ids: list[str],
        *,
        collection_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> Sequence[Episode]:
        """Return episodes for the given collections with pagination."""
        query = select(Episode).where(Episode.collection_id.in_(collection_ids))
        if collection_id:
            query = query.where(Episode.collection_id == collection_id)
        query = query.order_by(Episode.created_at.desc()).offset(offset).limit(limit)
        result = await db.execute(query)
        return result.scalars().all()

    @classmethod
    async def count_since(cls, db: AsyncSession, since: datetime) -> int:
        """Count episodes created since a given timestamp."""
        result = await db.execute(
            select(func.count(Episode.id)).where(Episode.created_at >= since)
        )
        return result.scalar() or 0

    @classmethod
    async def count_all(cls, db: AsyncSession) -> int:
        """Count all episodes."""
        return (await db.execute(select(func.count(Episode.id)))).scalar() or 0

    @classmethod
    async def count_all_completed(cls, db: AsyncSession) -> int:
        """Count all completed episodes."""
        return (await db.execute(
            select(func.count(Episode.id)).where(Episode.status == "completed")
        )).scalar() or 0

    @classmethod
    async def count_by_status_for_collection_ids(
        cls,
        db: AsyncSession,
        collection_ids: list[str],
        *,
        status: str,
    ) -> dict[str, int]:
        """Count episodes with a specific status per collection.

        Returns ``{collection_id: count}``.
        """
        if not collection_ids:
            return {}
        result = await db.execute(
            select(Episode.collection_id, func.count(Episode.id))
            .where(
                Episode.collection_id.in_(collection_ids),
                Episode.status == status,
            )
            .group_by(Episode.collection_id)
        )
        return {row[0]: row[1] for row in result.all()}

    @classmethod
    async def get_leaderboard(
        cls, db: AsyncSession, since: datetime, limit: int = 5
    ) -> list:
        """Operator leaderboard: top operators by episode count since a given date.

        Returns raw rows of (operator_id, display_name, episodes_this_week).
        Requires join with User model (imported lazily).
        """
        from core.models import User

        query = (
            select(
                Episode.operator_id,
                User.display_name,
                func.count(Episode.id).label("episodes_this_week"),
            )
            .join(User, User.id == Episode.operator_id)
            .where(Episode.created_at >= since)
            .where(Episode.operator_id.isnot(None))
            .group_by(Episode.operator_id, User.display_name)
            .order_by(func.count(Episode.id).desc())
            .limit(limit)
        )
        result = await db.execute(query)
        return result.all()
