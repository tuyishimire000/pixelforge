"""DatasetUpload and QcResult repositories."""
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from sqlalchemy import case as sa_case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.upload.model import DatasetUpload, QcResult
from core.models import Episode, TaskCollection, Task
from core.base.repository import BaseRepository


class DatasetUploadRepo(BaseRepository[DatasetUpload]):
    model = DatasetUpload

    @classmethod
    async def count_by_status_global(cls, db: AsyncSession, status: str) -> int:
        """Count uploads with a specific status across all stations."""
        result = await db.execute(
            select(func.count(DatasetUpload.id)).where(DatasetUpload.status == status)
        )
        return result.scalar() or 0

    @classmethod
    async def list_recent_by_statuses(
        cls,
        db: AsyncSession,
        statuses: list[str],
        limit: int = 20,
    ) -> Sequence[DatasetUpload]:
        """Return recent uploads matching any of the given statuses."""
        result = await db.execute(
            select(DatasetUpload)
            .where(DatasetUpload.status.in_(statuses))
            .order_by(DatasetUpload.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()

    @classmethod
    async def get_completed_for_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> DatasetUpload | None:
        """Get the completed upload record for an episode (QC trigger lookup)."""
        result = await db.execute(
            select(DatasetUpload)
            .where(DatasetUpload.episode_id == episode_id)
            .where(DatasetUpload.status == "completed")
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_verified_for_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> DatasetUpload | None:
        """Get the completed/verified upload record for an episode."""
        result = await db.execute(
            select(DatasetUpload)
            .where(DatasetUpload.episode_id == episode_id)
            .where(DatasetUpload.status.in_(("completed", "verified")))
            .limit(1)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_summary_counts(
        cls, db: AsyncSession, station_id: str | None = None
    ) -> dict:
        """Upload summary stats grouped by status, optionally filtered by station."""
        query = select(DatasetUpload.status, func.count()).group_by(DatasetUpload.status)
        if station_id:
            query = query.where(DatasetUpload.station_id == station_id)
        result = await db.execute(query)
        return {row[0]: row[1] for row in result.all()}


class QcResultRepo(BaseRepository[QcResult]):
    model = QcResult

    @classmethod
    async def get_by_episode(
        cls, db: AsyncSession, episode_id: str
    ) -> QcResult | None:
        """Look up QC result by episode FK."""
        result = await db.execute(
            select(QcResult).where(QcResult.episode_id == episode_id)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_with_context(
        cls, db: AsyncSession, qc_id: str
    ) -> dict[str, Any] | None:
        """Join Episode + Collection + Task for enriched QC response."""
        result = await db.execute(
            select(QcResult, Episode, TaskCollection, Task)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(Task, TaskCollection.task_id == Task.id)
            .where(QcResult.id == qc_id)
        )
        row = result.one_or_none()
        if row is None:
            return None
        qc, episode, collection, task = row.tuple()
        return {
            "qc_result": qc,
            "episode": episode,
            "collection": collection,
            "task": task,
        }

    @classmethod
    async def list_queue(
        cls,
        db: AsyncSession,
        status: str | None = None,
        collection_id: str | None = None,
        task_id: str | None = None,
        user_id: str | None = None,
        assigned_to_me: str | None = None,
    ) -> Sequence:
        """Complex filtered QC queue with optional join filters."""
        query = (
            select(QcResult, Episode, TaskCollection)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
        )
        if status is not None:
            query = query.where(QcResult.status == status)
        if collection_id is not None:
            query = query.where(Episode.collection_id == collection_id)
        if task_id is not None:
            query = query.where(TaskCollection.task_id == task_id)
        if user_id is not None:
            query = query.where(QcResult.reviewer_id == user_id)
        if assigned_to_me is not None:
            query = query.where(QcResult.reviewer_id == assigned_to_me)
        query = query.order_by(QcResult.created_at.desc())
        result = await db.execute(query)
        return result.all()

    @classmethod
    async def count_by_status(cls, db: AsyncSession) -> dict:
        """Group QC results by status and return counts."""
        result = await db.execute(
            select(QcResult.status, func.count(QcResult.id)).group_by(
                QcResult.status
            )
        )
        return dict(result.all())

    @classmethod
    async def get_collection_metrics(
        cls, db: AsyncSession, collection_id: str
    ) -> dict:
        """Aggregated QC metrics for a collection."""
        result = await db.execute(
            select(QcResult.status, func.count(QcResult.id))
            .join(Episode, QcResult.episode_id == Episode.id)
            .where(Episode.collection_id == collection_id)
            .group_by(QcResult.status)
        )
        return dict(result.all())

    @classmethod
    async def count_by_status_for_episodes(
        cls, db: AsyncSession, episode_ids: list[str]
    ) -> dict[str, int]:
        """Group QC results by status for specific episodes and return counts."""
        result = await db.execute(
            select(QcResult.status, func.count())
            .where(QcResult.episode_id.in_(episode_ids))
            .group_by(QcResult.status)
        )
        return dict(result.all())

    @classmethod
    async def list_for_episodes(
        cls, db: AsyncSession, episode_ids: list[str]
    ) -> Sequence[QcResult]:
        """Bulk load QC results for a list of episode IDs."""
        result = await db.execute(
            select(QcResult).where(QcResult.episode_id.in_(episode_ids))
        )
        return result.scalars().all()

    @classmethod
    async def get_operator_feedback(
        cls, db: AsyncSession, operator_id: str, limit: int = 20
    ) -> tuple[list, dict[str, int]]:
        """Return rejected/flagged episodes with reviewer feedback plus status aggregate."""
        from core.models import User

        feedback_query = (
            select(QcResult, Episode, TaskCollection, Task, User)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(Task, TaskCollection.task_id == Task.id)
            .outerjoin(User, QcResult.reviewer_id == User.id)
            .where(Episode.operator_id == operator_id)
            .where(QcResult.status.in_(("rejected", "flagged")))
            .order_by(QcResult.reviewed_at.desc().nullslast())
            .limit(limit)
        )
        feedback_result = await db.execute(feedback_query)
        rows = feedback_result.all()

        agg_query = (
            select(QcResult.status, func.count())
            .join(Episode, QcResult.episode_id == Episode.id)
            .where(Episode.operator_id == operator_id)
            .where(QcResult.status.notin_(("pending", "discarded")))
            .group_by(QcResult.status)
        )
        agg_result = await db.execute(agg_query)
        status_counts = dict(agg_result.all())

        return rows, status_counts

    @classmethod
    async def count_approved_rejected_for_operator(
        cls, db: AsyncSession, operator_id: str
    ) -> tuple[int, int]:
        """Return (approved_count, rejected_count) for a specific operator's episodes."""
        approved = (await db.execute(
            select(func.count(QcResult.id))
            .join(Episode, Episode.id == QcResult.episode_id)
            .where(Episode.operator_id == operator_id)
            .where(QcResult.status == "approved")
        )).scalar() or 0
        rejected = (await db.execute(
            select(func.count(QcResult.id))
            .join(Episode, Episode.id == QcResult.episode_id)
            .where(Episode.operator_id == operator_id)
            .where(QcResult.status == "rejected")
        )).scalar() or 0
        return approved, rejected

    @classmethod
    async def count_approved_rejected_for_operators(
        cls, db: AsyncSession, operator_ids: list[str]
    ) -> dict[str, tuple[int, int]]:
        """Batch version: {operator_id: (approved, rejected)} for multiple operators."""
        if not operator_ids:
            return {}
        result = await db.execute(
            select(Episode.operator_id, QcResult.status, func.count(QcResult.id))
            .join(Episode, Episode.id == QcResult.episode_id)
            .where(
                Episode.operator_id.in_(operator_ids),
                QcResult.status.in_(("approved", "rejected")),
            )
            .group_by(Episode.operator_id, QcResult.status)
        )
        counts: dict[str, tuple[int, int]] = {}
        for op_id, qc_status, cnt in result.all():
            approved, rejected = counts.get(op_id, (0, 0))
            if qc_status == "approved":
                counts[op_id] = (approved + cnt, rejected)
            else:
                counts[op_id] = (approved, rejected + cnt)
        return counts

    @classmethod
    async def list_unassigned_for_distribution(
        cls,
        db: AsyncSession,
        source_task_ids: list[str] | None = None,
        source_collection_ids: list[str] | None = None,
        qc_filter: str = "unreviewed",
    ) -> list:
        """Fetch QC results with episodes that haven't been assigned yet."""
        from core.models import QcAssignment

        qc_query = (
            select(QcResult, Episode)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .outerjoin(QcAssignment, QcAssignment.qc_result_id == QcResult.id)
            .where(QcAssignment.id.is_(None))
        )

        if source_collection_ids:
            qc_query = qc_query.where(Episode.collection_id.in_(source_collection_ids))
        if source_task_ids:
            qc_query = qc_query.where(TaskCollection.task_id.in_(source_task_ids))

        if qc_filter == "unreviewed":
            qc_query = qc_query.where(QcResult.status.in_(("needs_review", "flagged")))
        elif qc_filter == "flagged_only":
            qc_query = qc_query.where(QcResult.status == "flagged")

        result = await db.execute(qc_query)
        return result.all()

    @classmethod
    async def get_zscore_stats(
        cls, db: AsyncSession, collection_id: str
    ) -> dict:
        """Z-score computation stats for duration within a collection."""
        result = await db.execute(
            select(
                func.avg(Episode.duration_secs),
                func.stddev(Episode.duration_secs),
            )
            .join(QcResult, QcResult.episode_id == Episode.id)
            .where(Episode.collection_id == collection_id)
            .where(Episode.status == "completed")
        )
        row = result.one_or_none()
        if row is None:
            return {"mean": 0.0, "stddev": 0.0}
        mean_val, stddev_val = row.tuple()
        return {
            "mean": float(mean_val) if mean_val is not None else 0.0,
            "stddev": float(stddev_val) if stddev_val is not None else 0.0,
        }

    @classmethod
    async def get_jerk_action_stats_for_task(
        cls, db: AsyncSession, task_id: str
    ) -> dict[str, tuple[float, float, int]]:
        """Query existing QC results for jerk and action norm stats across all
        collections in a task.  Returns {metric: (mean, std, count)}."""
        result = await db.execute(
            select(QcResult.mean_jerk, QcResult.mean_action_norm)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .where(TaskCollection.task_id == task_id)
            .where(QcResult.status.in_(("needs_review", "flagged", "approved")))
        )
        rows = result.all()
        import numpy as np
        stats: dict[str, tuple[float, float, int]] = {}
        for key in ("mean_jerk", "mean_action_norm"):
            idx = 0 if key == "mean_jerk" else 1
            values = [r[idx] for r in rows if r[idx] is not None]
            if values:
                arr = np.array(values, dtype=np.float64)
                stats[key] = (float(np.mean(arr)), float(np.std(arr)), len(values))
        return stats

    @classmethod
    async def list_with_episodes_for_collection(
        cls, db: AsyncSession, collection_id: str, statuses: tuple = ("needs_review", "flagged", "approved")
    ) -> list:
        """List QC results with episodes for a collection, filtered by status."""
        result = await db.execute(
            select(QcResult, Episode)
            .join(Episode, QcResult.episode_id == Episode.id)
            .where(Episode.collection_id == collection_id)
            .where(QcResult.status.in_(statuses))
        )
        return result.all()

    @classmethod
    async def list_with_episodes_for_task(
        cls, db: AsyncSession, task_id: str, statuses: tuple = ("needs_review", "flagged", "approved")
    ) -> list:
        """List QC results with episodes for all collections in a task."""
        result = await db.execute(
            select(QcResult, Episode)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .where(TaskCollection.task_id == task_id)
            .where(QcResult.status.in_(statuses))
        )
        return result.all()

    @classmethod
    async def get_with_episode(
        cls, db: AsyncSession, qc_id: str
    ) -> tuple | None:
        """Get QC result joined with its episode. Returns (QcResult, Episode) or None."""
        result = await db.execute(
            select(QcResult, Episode)
            .join(Episode, QcResult.episode_id == Episode.id)
            .where(QcResult.id == qc_id)
        )
        return result.first()

    @classmethod
    async def exists_for_episode(cls, db: AsyncSession, episode_id: str) -> bool:
        """Check if a QC result already exists for an episode."""
        result = await db.execute(
            select(QcResult.id).where(QcResult.episode_id == episode_id).limit(1)
        )
        return result.scalar_one_or_none() is not None

    @classmethod
    async def get_task_summary(cls, db: AsyncSession) -> list:
        """QC summary grouped by task with per-status counts."""
        from sqlalchemy import case as sa_case

        def _count_status(s: str):
            return func.count(sa_case((QcResult.status == s, 1)))

        query = (
            select(
                Task.id.label("task_id"),
                Task.name.label("task_name"),
                Task.description.label("task_description"),
                func.count(QcResult.id).label("total_episodes"),
                _count_status("pending").label("pending_count"),
                _count_status("flagged").label("flagged_count"),
                _count_status("needs_review").label("needs_review_count"),
                _count_status("approved").label("approved_count"),
                _count_status("rejected").label("rejected_count"),
            )
            .select_from(QcResult)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(Task, TaskCollection.task_id == Task.id)
            .where(QcResult.status != "discarded")
            .where(Task.is_archived == False)  # noqa: E712
            .group_by(Task.id, Task.name, Task.description)
        )
        result = await db.execute(query)
        return result.all()

    @classmethod
    async def list_queue_with_context(
        cls,
        db: AsyncSession,
        *,
        qc_status: str | None = None,
        collection_id: str | None = None,
        task_id: str | None = None,
        assigned_to_me: bool = False,
        user_id: str | None = None,
        user_role: str | None = None,
    ) -> list:
        """Complex filtered QC queue with full context."""
        from core.models import QcAssignment

        query = (
            select(QcResult, Episode, TaskCollection, Task)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(Task, TaskCollection.task_id == Task.id)
        )

        if assigned_to_me and user_id:
            query = query.join(
                QcAssignment,
                (QcAssignment.qc_result_id == QcResult.id) & (QcAssignment.reviewer_id == user_id),
            )
        elif user_role == "operator" and user_id:
            query = query.where(Episode.operator_id != user_id)

        if qc_status:
            query = query.where(QcResult.status == qc_status)
        else:
            query = query.where(QcResult.status.notin_(("pending", "discarded")))

        if collection_id:
            if assigned_to_me:
                query = query.where(QcAssignment.collection_id == collection_id)
            else:
                query = query.where(Episode.collection_id == collection_id)

        if task_id:
            query = query.where(TaskCollection.task_id == task_id)

        result = await db.execute(query)
        return result.all()

    # ------------------------------------------------------------------
    # Queue-based review: claim / count / progress
    # ------------------------------------------------------------------

    @classmethod
    async def claim_next_for_review(
        cls,
        db: AsyncSession,
        reviewer_id: str,
        claim_timeout_minutes: int = 30,
    ) -> dict[str, Any] | None:
        """Atomically claim the next QC item for review.

        Uses FOR UPDATE SKIP LOCKED on QcResult only (single-table lock
        to avoid greenlet errors with async drivers), then fetches context
        in a separate read query.
        """
        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=claim_timeout_minutes)

        # Step 1: claim the QcResult row with FOR UPDATE SKIP LOCKED
        # Join through Episode → Collection → Task so we can order by task priority.
        claim_stmt = (
            select(QcResult.id)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(Task, TaskCollection.task_id == Task.id)
            .where(QcResult.status.in_(("needs_review", "flagged")))
            .where(Episode.operator_id != reviewer_id)
            .where(
                or_(
                    QcResult.claimed_by.is_(None),
                    QcResult.claimed_at.is_(None),
                    QcResult.claimed_at < stale_cutoff,
                    QcResult.claimed_by == reviewer_id,
                )
            )
            .order_by(Task.review_priority.desc(), QcResult.created_at.asc())
            .with_for_update(of=QcResult, skip_locked=True)
            .limit(1)
        )

        qc_id = (await db.execute(claim_stmt)).scalar_one_or_none()
        if qc_id is None:
            return None

        # Step 2: update the claim
        qc = await cls.get(db, qc_id)
        if qc is None:
            return None
        qc.claimed_by = reviewer_id
        qc.claimed_at = datetime.now(timezone.utc)
        await db.flush()

        # Step 3: fetch full context
        ctx = await cls.get_with_context(db, qc_id)
        return ctx

    @classmethod
    async def count_review_queue(
        cls,
        db: AsyncSession,
        reviewer_id: str,
        claim_timeout_minutes: int = 30,
    ) -> int:
        """Count QC items available for review. Mirrors claim filters."""
        stale_cutoff = datetime.now(timezone.utc) - timedelta(minutes=claim_timeout_minutes)

        stmt = (
            select(func.count(QcResult.id))
            .join(Episode, QcResult.episode_id == Episode.id)
            .where(QcResult.status.in_(("needs_review", "flagged")))
            .where(Episode.operator_id != reviewer_id)
            .where(
                or_(
                    QcResult.claimed_by.is_(None),
                    QcResult.claimed_at.is_(None),
                    QcResult.claimed_at < stale_cutoff,
                    QcResult.claimed_by == reviewer_id,
                )
            )
        )
        return (await db.execute(stmt)).scalar() or 0

    @classmethod
    async def get_my_review_progress(
        cls, db: AsyncSession, reviewer_id: str
    ) -> dict:
        """Reviewer progress stats: all-time + today counts and avg review time."""
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

        result = await db.execute(
            select(
                func.count(QcResult.id).label("total_reviewed"),
                func.count(sa_case((QcResult.status == "approved", 1))).label("approved"),
                func.count(sa_case((QcResult.status == "rejected", 1))).label("rejected"),
                func.count(sa_case((QcResult.reviewed_at >= today, 1))).label("today_reviewed"),
                func.count(
                    sa_case(((QcResult.status == "approved") & (QcResult.reviewed_at >= today), 1))
                ).label("today_approved"),
                func.count(
                    sa_case(((QcResult.status == "rejected") & (QcResult.reviewed_at >= today), 1))
                ).label("today_rejected"),
            )
            .where(QcResult.reviewer_id == reviewer_id)
            .where(QcResult.status.in_(("approved", "rejected")))
        )
        row = result.one()

        # Avg seconds per review (claimed_at -> reviewed_at)
        avg_result = await db.execute(
            select(
                func.avg(
                    func.extract("epoch", QcResult.reviewed_at) - func.extract("epoch", QcResult.claimed_at)
                ),
            )
            .where(QcResult.reviewer_id == reviewer_id)
            .where(QcResult.status.in_(("approved", "rejected")))
            .where(QcResult.claimed_at.isnot(None))
            .where(QcResult.reviewed_at.isnot(None))
        )
        avg_secs = avg_result.scalar()

        today_avg_result = await db.execute(
            select(
                func.avg(
                    func.extract("epoch", QcResult.reviewed_at) - func.extract("epoch", QcResult.claimed_at)
                ),
            )
            .where(QcResult.reviewer_id == reviewer_id)
            .where(QcResult.status.in_(("approved", "rejected")))
            .where(QcResult.claimed_at.isnot(None))
            .where(QcResult.reviewed_at.isnot(None))
            .where(QcResult.reviewed_at >= today)
        )
        today_avg_secs = today_avg_result.scalar()

        return {
            "total_reviewed": row.total_reviewed,
            "approved": row.approved,
            "rejected": row.rejected,
            "today_reviewed": row.today_reviewed,
            "today_approved": row.today_approved,
            "today_rejected": row.today_rejected,
            "avg_seconds_per_review": round(avg_secs, 1) if avg_secs is not None else None,
            "today_avg_seconds_per_review": round(today_avg_secs, 1) if today_avg_secs is not None else None,
        }
