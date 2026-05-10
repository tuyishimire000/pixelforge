"""Ego segment repository."""

from typing import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from core.base.repository import BaseRepository
from core.domains.ego_segment.model import EgoSegment


class EgoSegmentRepo(BaseRepository[EgoSegment]):
    model = EgoSegment

    @classmethod
    async def list_by_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> Sequence[EgoSegment]:
        """List all segments for an episode."""
        result = await db.execute(
            select(EgoSegment)
            .where(EgoSegment.episode_id == episode_id)
            .order_by(EgoSegment.start_s)
        )
        return result.scalars().all()

    @classmethod
    async def list_by_dataset(
        cls, db: AsyncSession, dataset_id: str, *, limit: int = 500
    ) -> Sequence[EgoSegment]:
        """List all segments for a dataset (paginated)."""
        result = await db.execute(
            select(EgoSegment)
            .where(EgoSegment.dataset_id == dataset_id)
            .order_by(EgoSegment.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()

    # ------------------------------------------------------------------
    # Sync methods for standalone workers (never used by FastAPI)
    # ------------------------------------------------------------------

    @classmethod
    def list_pending_for_episode_sync(
        cls, session: Session, episode_id: str
    ) -> list[EgoSegment]:
        """Fetch all pending segments for an episode, ordered by start time."""
        result = session.execute(
            select(EgoSegment)
            .where(EgoSegment.episode_id == episode_id)
            .where(EgoSegment.status == "pending")
            .order_by(EgoSegment.start_s)
        )
        return list(result.scalars().all())

    @classmethod
    def claim_for_stage_sync(
        cls, session: Session, current_status: str, set_status: str,
    ) -> EgoSegment | None:
        """Atomically claim one segment for a pipeline stage (FOR UPDATE SKIP LOCKED).

        Finds a segment with current_status, sets it to set_status, and returns it.
        Commits immediately so the connection isn't held during long processing.
        """
        # Subquery to find the row, then UPDATE ... RETURNING in one shot
        subq = (
            select(EgoSegment.id)
            .where(EgoSegment.status == current_status)
            .order_by(EgoSegment.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
            .scalar_subquery()
        )
        result = session.execute(
            update(EgoSegment)
            .where(EgoSegment.id == subq)
            .values(status=set_status)
            .returning(EgoSegment)
        )
        row = result.scalar_one_or_none()
        if row:
            # Eagerly load all attributes before commit so the object
            # remains usable after the session closes (detached state).
            session.flush()
            session.expire(row)
            session.refresh(row)
            session.commit()
        return row

    @classmethod
    def check_all_done_sync(
        cls, session: Session, episode_id: str
    ) -> bool:
        """Return True if no pending segments remain for this episode."""
        count = session.execute(
            select(func.count(EgoSegment.id))
            .where(EgoSegment.episode_id == episode_id)
            .where(EgoSegment.status == "pending")
        ).scalar_one()
        return count == 0
