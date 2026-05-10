"""Ego episode repository."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import case, exists, extract, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from core.base.repository import BaseRepository
from core.domains.ego_dataset.model import EgoDataset
from core.domains.ego_episode.model import EgoEpisode
from core.domains.ego_segment.model import EgoSegment


_PIPELINE_PREFIXES = ("clean/", "hamer/", "previews/", "rrd/")


class EgoEpisodeRepo(BaseRepository[EgoEpisode]):
    model = EgoEpisode

    @classmethod
    async def create(cls, db: AsyncSession, **kwargs) -> EgoEpisode:
        s3_key = kwargs.get("s3_key")
        if s3_key and any(s3_key.startswith(p) for p in _PIPELINE_PREFIXES):
            raise ValueError(
                f"Refusing to create episode with pipeline-output s3_key: {s3_key}"
            )
        return await super().create(db, **kwargs)

    @classmethod
    async def list_by_dataset(
        cls,
        db: AsyncSession,
        dataset_id: str,
        *,
        status: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[EgoEpisode], int]:
        """Paginated episode list for a dataset with optional filters."""
        base = select(EgoEpisode).where(EgoEpisode.dataset_id == dataset_id)
        if status:
            base = base.where(EgoEpisode.status == status)

        total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        rows = (
            await db.execute(
                base.order_by(EgoEpisode.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return list(rows), total

    @classmethod
    async def count_by_proxy_status(cls, db: AsyncSession) -> dict[str, int]:
        """Global proxy generation status counts."""
        result = await db.execute(
            select(EgoEpisode.proxy_status, func.count(EgoEpisode.id))
            .group_by(EgoEpisode.proxy_status)
        )
        return dict(result.all())

    @classmethod
    async def count_by_episode_status(cls, db: AsyncSession) -> dict[str, int]:
        """Global episode pipeline status counts."""
        result = await db.execute(
            select(EgoEpisode.status, func.count(EgoEpisode.id))
            .group_by(EgoEpisode.status)
        )
        return dict(result.all())

    @classmethod
    async def get_dataset_episode_stats(cls, db: AsyncSession, dataset_id: str) -> dict:
        """Summary stats for episodes within a dataset."""
        result = await db.execute(
            select(
                func.count(EgoEpisode.id),
                func.coalesce(func.sum(EgoEpisode.duration_s), 0.0),
                func.coalesce(func.sum(EgoEpisode.file_size_bytes), 0),
            ).where(EgoEpisode.dataset_id == dataset_id)
        )
        row = result.one()
        return {
            "episode_count": row[0],
            "total_duration_s": float(row[1]),
            "total_size_bytes": row[2],
        }

    @classmethod
    async def sum_duration(cls, db: AsyncSession) -> float:
        """Total duration of all ego episodes in seconds."""
        result = await db.execute(
            select(func.coalesce(func.sum(EgoEpisode.duration_s), 0.0))
        )
        return float(result.scalar_one())

    @classmethod
    async def count(cls, db: AsyncSession, **filters) -> int:
        """Count episodes with optional filters."""
        query = select(func.count(EgoEpisode.id))
        for field, value in filters.items():
            if value is not None and hasattr(EgoEpisode, field):
                query = query.where(getattr(EgoEpisode, field) == value)
        return (await db.execute(query)).scalar_one()

    @classmethod
    async def list_global(
        cls,
        db: AsyncSession,
        *,
        dataset_id: str | None = None,
        status: str | None = None,
        proxy_status: str | None = None,
        has_segments: bool | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[EgoEpisode], int]:
        """Paginated cross-dataset episode listing with filters."""
        base = select(EgoEpisode)
        if dataset_id:
            base = base.where(EgoEpisode.dataset_id == dataset_id)
        if status:
            base = base.where(EgoEpisode.status == status)
        if proxy_status:
            base = base.where(EgoEpisode.proxy_status == proxy_status)
        if has_segments is True:
            base = base.where(
                exists(
                    select(EgoSegment.id).where(EgoSegment.episode_id == EgoEpisode.id)
                )
            )
        elif has_segments is False:
            base = base.where(
                ~exists(
                    select(EgoSegment.id).where(EgoSegment.episode_id == EgoEpisode.id)
                )
            )
        if search:
            pattern = f"%{search}%"
            base = base.where(
                EgoEpisode.filename.ilike(pattern) | EgoEpisode.session_name.ilike(pattern)
            )

        total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        rows = (
            await db.execute(
                base.order_by(EgoEpisode.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return list(rows), total

    @classmethod
    async def list_review_queue(
        cls,
        db: AsyncSession,
        *,
        dataset_id: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[EgoEpisode], int]:
        """Episodes needing segment review: uploaded, proxy ready, pending QC, no segments yet."""
        base = (
            select(EgoEpisode)
            .where(EgoEpisode.status == "uploaded")
            .where(EgoEpisode.proxy_status == "ready")
            .where(EgoEpisode.qc_status == "pending")
            .where(
                ~exists(
                    select(EgoSegment.id).where(EgoSegment.episode_id == EgoEpisode.id)
                )
            )
        )
        if dataset_id:
            base = base.where(EgoEpisode.dataset_id == dataset_id)

        total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        rows = (
            await db.execute(
                base.order_by(EgoEpisode.created_at.asc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return list(rows), total

    # ------------------------------------------------------------------
    # Standalone review: claim + stats
    # ------------------------------------------------------------------

    @classmethod
    async def claim_next_for_review(
        cls,
        db: AsyncSession,
        reviewer_id: str,
        claim_timeout_minutes: int = 30,
    ) -> EgoEpisode | None:
        """Atomically claim the next episode for segment review.

        Finds episodes that are uploaded, proxy ready, no segments,
        qc_status pending, and not currently claimed by someone else
        (or claim expired). Uses FOR UPDATE SKIP LOCKED for concurrency.
        """
        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=claim_timeout_minutes)

        stmt = (
            select(EgoEpisode)
            .join(EgoDataset, EgoEpisode.dataset_id == EgoDataset.id)
            .where(EgoEpisode.status == "uploaded")
            .where(EgoEpisode.proxy_status == "ready")
            .where(EgoEpisode.qc_status == "pending")
            .where(
                ~exists(
                    select(EgoSegment.id).where(EgoSegment.episode_id == EgoEpisode.id)
                )
            )
            .where(
                or_(
                    EgoEpisode.qc_reviewer_id.is_(None),
                    EgoEpisode.qc_claimed_at.is_(None),
                    EgoEpisode.qc_claimed_at < stale_cutoff,
                    EgoEpisode.qc_reviewer_id == reviewer_id,
                )
            )
            .order_by(EgoDataset.review_priority.desc(), EgoEpisode.created_at.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        )

        row = (await db.execute(stmt)).scalar_one_or_none()
        if row:
            row.qc_reviewer_id = reviewer_id
            row.qc_claimed_at = datetime.now(timezone.utc)
            await db.flush()
        return row

    @classmethod
    async def peek_next_for_review(
        cls,
        db: AsyncSession,
        exclude_episode_id: str | None = None,
    ) -> EgoEpisode | None:
        """Return the next reviewable episode without claiming it (read-only)."""
        stmt = (
            select(EgoEpisode)
            .where(EgoEpisode.status == "uploaded")
            .where(EgoEpisode.proxy_status == "ready")
            .where(EgoEpisode.qc_status == "pending")
            .where(
                ~exists(
                    select(EgoSegment.id).where(EgoSegment.episode_id == EgoEpisode.id)
                )
            )
            .where(
                or_(
                    EgoEpisode.qc_reviewer_id.is_(None),
                    EgoEpisode.qc_claimed_at.is_(None),
                )
            )
            .order_by(EgoEpisode.created_at.asc())
            .limit(1)
        )
        if exclude_episode_id:
            stmt = stmt.where(EgoEpisode.id != exclude_episode_id)
        return (await db.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def count_review_queue(
        cls,
        db: AsyncSession,
        reviewer_id: str | None = None,
        claim_timeout_minutes: int = 30,
    ) -> int:
        """Count episodes available for segment review.

        Mirrors the filters in claim_next_for_review so the count
        reflects what a reviewer can actually claim.
        """
        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=claim_timeout_minutes)
        stmt = (
            select(func.count(EgoEpisode.id))
            .where(EgoEpisode.status == "uploaded")
            .where(EgoEpisode.proxy_status == "ready")
            .where(EgoEpisode.qc_status == "pending")
            .where(
                ~exists(
                    select(EgoSegment.id).where(EgoSegment.episode_id == EgoEpisode.id)
                )
            )
        )
        # Exclude episodes actively claimed by someone else
        claim_filter = or_(
            EgoEpisode.qc_reviewer_id.is_(None),
            EgoEpisode.qc_claimed_at.is_(None),
            EgoEpisode.qc_claimed_at < stale_cutoff,
        )
        if reviewer_id:
            claim_filter = or_(claim_filter, EgoEpisode.qc_reviewer_id == reviewer_id)
        stmt = stmt.where(claim_filter)
        return (await db.execute(stmt)).scalar_one()

    @classmethod
    async def get_my_review_progress(cls, db: AsyncSession, reviewer_id: str) -> dict:
        """Rich per-reviewer progress: all-time + today counts, avg time, throughput."""
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )

        time_diff = extract("epoch", EgoEpisode.qc_reviewed_at - EgoEpisode.qc_claimed_at)
        reviewed_filter = EgoEpisode.qc_status.in_(["passed", "rejected"])
        has_times = EgoEpisode.qc_claimed_at.isnot(None) & EgoEpisode.qc_reviewed_at.isnot(None)
        today_filter = EgoEpisode.qc_reviewed_at >= today_start

        ep_row = (
            await db.execute(
                select(
                    func.count(case((EgoEpisode.qc_status == "passed", 1))).label("passed"),
                    func.count(case((EgoEpisode.qc_status == "rejected", 1))).label("rejected"),
                    func.count(case((reviewed_filter & today_filter, 1))).label("today_reviewed"),
                    func.count(case((
                        (EgoEpisode.qc_status == "passed") & today_filter, 1,
                    ))).label("today_passed"),
                    func.count(case((
                        (EgoEpisode.qc_status == "rejected") & today_filter, 1,
                    ))).label("today_rejected"),
                    func.avg(case((has_times & reviewed_filter, time_diff))).label("avg_secs"),
                    func.avg(case((has_times & reviewed_filter & today_filter, time_diff))).label("today_avg_secs"),
                    func.min(case((today_filter & reviewed_filter, EgoEpisode.qc_reviewed_at))).label("today_first"),
                )
                .where(EgoEpisode.qc_reviewer_id == reviewer_id)
                .where(reviewed_filter)
            )
        ).one()

        # Segment counts (all-time + today) — only from passed episodes
        seg_row = (
            await db.execute(
                select(
                    func.count(EgoSegment.id).label("total"),
                    func.count(case((EgoEpisode.qc_reviewed_at >= today_start, EgoSegment.id))).label("today"),
                )
                .join(EgoEpisode, EgoEpisode.id == EgoSegment.episode_id)
                .where(EgoEpisode.qc_reviewer_id == reviewer_id)
                .where(EgoEpisode.qc_status == "passed")
            )
        ).one()

        passed = ep_row.passed or 0
        rejected = ep_row.rejected or 0
        today_reviewed = ep_row.today_reviewed or 0

        # Derive throughput (only meaningful with >= 3 reviews)
        today_eph = None
        if today_reviewed >= 3 and ep_row.today_first:
            hours = (datetime.now(timezone.utc) - ep_row.today_first).total_seconds() / 3600
            if hours > 0:
                today_eph = round(today_reviewed / hours, 1)

        return {
            "passed": passed,
            "rejected": rejected,
            "total_reviewed": passed + rejected,
            "segments_created": seg_row.total or 0,
            "today_reviewed": today_reviewed,
            "today_passed": ep_row.today_passed or 0,
            "today_rejected": ep_row.today_rejected or 0,
            "today_segments": seg_row.today or 0,
            "avg_seconds_per_episode": round(ep_row.avg_secs, 1) if ep_row.avg_secs else None,
            "today_avg_seconds_per_episode": round(ep_row.today_avg_secs, 1) if ep_row.today_avg_secs else None,
            "today_episodes_per_hour": today_eph,
        }

    @classmethod
    async def get_reviewer_stats(cls, db: AsyncSession) -> list[dict]:
        """Per-reviewer productivity: passed, rejected, total episodes, segment count, and throughput."""
        from core.domains.user.model import User

        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        time_diff = extract("epoch", EgoEpisode.qc_reviewed_at - EgoEpisode.qc_claimed_at)
        has_times = EgoEpisode.qc_claimed_at.isnot(None) & EgoEpisode.qc_reviewed_at.isnot(None)
        today_filter = EgoEpisode.qc_reviewed_at >= today_start
        reviewed_filter = EgoEpisode.qc_status.in_(["passed", "rejected"])

        # Episode counts per reviewer (all-time + today + avg time)
        ep_stats = (
            await db.execute(
                select(
                    EgoEpisode.qc_reviewer_id,
                    User.display_name,
                    User.email,
                    func.count(case((EgoEpisode.qc_status == "passed", 1))).label("passed"),
                    func.count(case((EgoEpisode.qc_status == "rejected", 1))).label("rejected"),
                    func.count(case((today_filter, 1))).label("today_total"),
                    func.avg(case((has_times, time_diff))).label("avg_secs"),
                    func.min(case((today_filter, EgoEpisode.qc_reviewed_at))).label("today_first"),
                    func.min(EgoEpisode.qc_reviewed_at).label("first_review"),
                    func.max(EgoEpisode.qc_reviewed_at).label("last_review"),
                )
                .join(User, User.id == EgoEpisode.qc_reviewer_id)
                .where(EgoEpisode.qc_reviewer_id.isnot(None))
                .where(reviewed_filter)
                .group_by(EgoEpisode.qc_reviewer_id, User.display_name, User.email)
            )
        ).all()

        # Segment counts per reviewer (all-time + today)
        seg_rows = (
            await db.execute(
                select(
                    EgoEpisode.qc_reviewer_id,
                    func.count(EgoSegment.id).label("total"),
                    func.count(case((EgoEpisode.qc_reviewed_at >= today_start, EgoSegment.id))).label("today"),
                )
                .join(EgoSegment, EgoSegment.episode_id == EgoEpisode.id)
                .where(EgoEpisode.qc_reviewer_id.isnot(None))
                .where(EgoEpisode.qc_status == "passed")
                .group_by(EgoEpisode.qc_reviewer_id)
            )
        ).all()
        seg_map = {r.qc_reviewer_id: (r.total, r.today) for r in seg_rows}

        now = datetime.now(timezone.utc)
        results = []
        for row in ep_stats:
            today_total = row.today_total or 0
            today_eph = None
            if today_total >= 3 and row.today_first:
                hours = (now - row.today_first).total_seconds() / 3600
                if hours > 0:
                    today_eph = round(today_total / hours, 1)

            seg_total, seg_today = seg_map.get(row.qc_reviewer_id, (0, 0))
            results.append({
                "reviewer_id": row.qc_reviewer_id,
                "display_name": row.display_name,
                "email": row.email,
                "passed": row.passed,
                "rejected": row.rejected,
                "total": row.passed + row.rejected,
                "segments_created": seg_total,
                "first_review": row.first_review.isoformat() if row.first_review else None,
                "last_review": row.last_review.isoformat() if row.last_review else None,
                "today_total": today_total,
                "today_segments": seg_today,
                "avg_seconds_per_episode": round(row.avg_secs, 1) if row.avg_secs else None,
                "today_episodes_per_hour": today_eph,
            })
        return results

    # ------------------------------------------------------------------
    # Sync methods for standalone workers (never used by FastAPI)
    # ------------------------------------------------------------------

    @classmethod
    def claim_for_extract_sync(cls, session: Session) -> EgoEpisode | None:
        """Claim one pending episode for extract processing (FOR UPDATE SKIP LOCKED).

        Returns the episode with status atomically set to 'processing', or None.
        Caller must commit to release the lock.
        """
        row = session.execute(
            select(EgoEpisode)
            .where(EgoEpisode.status == "uploaded")
            .where(EgoEpisode.proxy_status == "pending")
            .order_by(EgoEpisode.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        ).scalar_one_or_none()
        if row:
            row.proxy_status = "generating"
            session.flush()
        return row

    @classmethod
    def claim_for_intervals_sync(cls, session: Session) -> EgoEpisode | None:
        """Claim one episode needing interval detection (FOR UPDATE SKIP LOCKED).

        Targets episodes with proxy ready but no suggested_intervals yet.
        """
        row = session.execute(
            select(EgoEpisode)
            .where(EgoEpisode.proxy_status == "ready")
            .where(EgoEpisode.suggested_intervals.is_(None))
            .order_by(EgoEpisode.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        ).scalar_one_or_none()
        return row

    @classmethod
    def claim_for_review_sync(cls, session: Session) -> EgoEpisode | None:
        """Claim one uploaded episode ready for segment review (FOR UPDATE SKIP LOCKED)."""
        row = session.execute(
            select(EgoEpisode)
            .where(EgoEpisode.status == "uploaded")
            .order_by(EgoEpisode.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        ).scalar_one_or_none()
        return row

    @classmethod
    def set_camera_info_sync(cls, session: Session, episode_id: str, camera_info: dict):
        """Store camera intrinsics on an episode (idempotent — only if NULL)."""
        session.execute(
            update(EgoEpisode)
            .where(EgoEpisode.id == episode_id)
            .where(EgoEpisode.camera_info.is_(None))
            .values(camera_info=camera_info)
        )
