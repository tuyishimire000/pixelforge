"""QC task summary, collection stats, result update, and recheck pipeline.

Extracted from api/routers/qc.py inline logic.
All functions accept AsyncSession as first parameter.
"""
import logging
from datetime import datetime, timezone

import boto3
import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import resolve_s3_for_upload
from core.domains.qc.analysis import apply_zscore_flags, run_qc_analysis
from core.models import QcResult
from core.models import Episode
from core.models import TaskCollection
from core.models import Task
from core.rules.state_machines import QC_TRANSITIONS, validate_transition
from core.repository import (
    CollectionRepo,
    DatasetUploadRepo,
    EpisodeRepo,
    QcAssignmentRepo,
    QcResultRepo,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Task summary
# ---------------------------------------------------------------------------


async def compute_task_summary(db: AsyncSession) -> list[dict]:
    """Compute QC summary grouped by task -- counts per status, pass rate (human-reviewed only)."""
    rows = await QcResultRepo.get_task_summary(db)

    summaries = []
    for row in rows:
        human_reviewed = row.approved_count + row.rejected_count
        pass_rate = round(row.approved_count / human_reviewed, 4) if human_reviewed > 0 else None
        needs_attention = row.needs_review_count + row.flagged_count
        summaries.append({
            "task_id": row.task_id,
            "task_name": row.task_name,
            "task_description": row.task_description,
            "total_episodes": row.total_episodes,
            "pending_count": row.pending_count,
            "flagged_count": row.flagged_count,
            "needs_review_count": row.needs_review_count,
            "approved_count": row.approved_count,
            "rejected_count": row.rejected_count,
            "human_reviewed": human_reviewed,
            "pass_rate": pass_rate,
            "needs_attention": needs_attention,
        })

    return summaries


# ---------------------------------------------------------------------------
# Enrich QC response
# ---------------------------------------------------------------------------


def enrich_qc_response(
    qc: QcResult,
    episode: Episode | None,
    collection: TaskCollection | None,
    task: Task | None,
) -> dict:
    """Build a dict suitable for QcResponse with context fields."""
    data = {c.key: getattr(qc, c.key) for c in QcResult.__table__.columns}
    data["collection_id"] = episode.collection_id if episode else None
    data["collection_name"] = collection.name if collection else None
    data["task_id"] = collection.task_id if collection else None
    data["task_name"] = task.name if task else None
    data["episode_index"] = episode.episode_index if episode else None
    data["duration_secs"] = episode.duration_secs if episode else None
    data["camera_config"] = episode.camera_config if episode else None
    return data


# ---------------------------------------------------------------------------
# Collection stats
# ---------------------------------------------------------------------------


async def compute_collection_stats(db: AsyncSession, collection_id: str) -> dict:
    """Compute aggregate QC stats for all episodes in a collection.

    Returns a dict with episode_count, per-metric stats, duration stats,
    and mean start/end states.
    """
    rows = await QcResultRepo.list_with_episodes_for_collection(
        db, collection_id, statuses=("needs_review", "flagged", "approved")
    )

    result = {"collection_id": collection_id, "episode_count": 0}

    if not rows:
        return result

    def _compute_stats(values: list[float]) -> dict:
        arr = np.array(values, dtype=np.float64)
        return {
            "mean": round(float(np.mean(arr)), 4),
            "std": round(float(np.std(arr)), 4),
            "min": round(float(np.min(arr)), 4),
            "max": round(float(np.max(arr)), 4),
            "p5": round(float(np.percentile(arr, 5)), 4),
            "p95": round(float(np.percentile(arr, 95)), 4),
            "count": len(arr),
        }

    metric_fields = [
        "hz_variance", "alignment_score", "dropped_frames", "frozen_frame_count",
        "mean_jerk", "max_jerk", "mean_action_norm", "max_action_norm", "idle_frame_count",
    ]
    metric_values: dict[str, list[float]] = {f: [] for f in metric_fields}
    duration_values: list[float] = []
    start_states: list[list[float]] = []
    end_states: list[list[float]] = []

    for qc, ep in rows:
        for field in metric_fields:
            val = getattr(qc, field, None)
            if val is not None:
                metric_values[field].append(float(val))
        if ep.duration_secs is not None and ep.duration_secs > 0:
            duration_values.append(ep.duration_secs)
        if qc.start_state and isinstance(qc.start_state, list):
            start_states.append(qc.start_state)
        if qc.end_state and isinstance(qc.end_state, list):
            end_states.append(qc.end_state)

    result["episode_count"] = len(rows)

    for field in metric_fields:
        if metric_values[field]:
            result[field] = _compute_stats(metric_values[field])

    if duration_values:
        result["duration_secs"] = _compute_stats(duration_values)

    if start_states:
        arr = np.array(start_states, dtype=np.float64)
        result["mean_start_state"] = np.mean(arr, axis=0).round(4).tolist()

    if end_states:
        arr = np.array(end_states, dtype=np.float64)
        result["mean_end_state"] = np.mean(arr, axis=0).round(4).tolist()

    return result


# ---------------------------------------------------------------------------
# Update QC result with assignment auto-update
# ---------------------------------------------------------------------------


async def update_qc_result(
    db: AsyncSession,
    qc: QcResult,
    episode: Episode,
    updates: dict,
    reviewer_id: str | None = None,
) -> QcResult:
    """Apply updates to a QC result with state machine enforcement and auto-update assignment.

    Validates status transitions. When status transitions to approved/rejected,
    automatically updates associated QcAssignment to reviewed status.

    Caller is responsible for commit.

    Raises ValueError for:
    - Invalid state transitions
    - Attempting to update non-updatable fields
    """
    if "status" in updates:
        try:
            validate_transition(qc.status, updates["status"], QC_TRANSITIONS)
        except ValueError:
            raise

    updatable_fields = {"status", "reviewer_id", "notes", "reviewed_at"}
    for field, value in updates.items():
        if field not in updatable_fields:
            raise ValueError(f"Field '{field}' cannot be updated via this endpoint")
        setattr(qc, field, value)

    # Auto-update QcAssignment if this QC result was assigned to a reviewer
    if "status" in updates and updates["status"] in ("approved", "rejected"):
        assignments = await QcAssignmentRepo.list(db, qc_result_id=qc.id)
        if assignments:
            assignment = assignments[0]
            assignment.status = "reviewed"
            assignment.reviewed_at = datetime.now(timezone.utc)

    # On approval, enqueue video sync to R2 for cloud-local annotation
    if "status" in updates and updates["status"] == "approved":
        try:
            from core.workflows.job_queue import enqueue_video_sync
            await enqueue_video_sync(episode.id)
        except Exception:
            # Non-fatal: sync can be retried manually. Don't block QC approval.
            import logging
            logging.getLogger(__name__).warning(
                "Failed to enqueue video sync for episode %s (Redis may be down)",
                episode.id, exc_info=True,
            )

    return qc


# ---------------------------------------------------------------------------
# Recheck pipeline
# ---------------------------------------------------------------------------


async def run_qc_recheck(
    db: AsyncSession,
    qc: QcResult,
    user_email: str,
) -> QcResult:
    """Re-run QC analysis on an existing result.

    Overwrites all metric fields with fresh results. Bypasses the state
    machine -- directly sets computed status (needs_review or flagged).

    Caller is responsible for commit.

    Raises ValueError if QC status is not in (pending, flagged, needs_review).
    Raises RuntimeError if analysis fails or no completed upload found.
    """
    if qc.status not in ("pending", "flagged", "needs_review"):
        raise ValueError(f"Cannot recheck QC in '{qc.status}' status")

    episode = await EpisodeRepo.get(db, qc.episode_id)
    if episode is None:
        raise ValueError("Episode not found")

    upload = await DatasetUploadRepo.get_verified_for_episode(db, episode.id)
    if not upload or not upload.s3_prefix:
        raise ValueError("No completed upload found for analysis")

    try:
        s3_cfg, bucket = await resolve_s3_for_upload(db, upload)
        s3_client = boto3.client("s3", **s3_cfg)
        metrics = run_qc_analysis(
            s3_client=s3_client,
            bucket=bucket,
            s3_prefix=upload.s3_prefix,
            episode_index=episode.episode_index,
            frame_count=episode.frame_count,
            duration_secs=episode.duration_secs,
            target_fps=30,
        )
    except Exception as exc:
        raise RuntimeError(f"Analysis failed: {str(exc)[:200]}") from exc

    # Apply z-score flags using task-level stats
    try:
        collection = await CollectionRepo.get(db, episode.collection_id)
        if collection:
            task_stats = await QcResultRepo.get_jerk_action_stats_for_task(db, collection.task_id)
            apply_zscore_flags(metrics, task_stats)
    except Exception:
        logger.warning("Z-score flagging failed during recheck %s", qc.id, exc_info=True)
    metrics.finalize()

    qc.status = metrics.status
    qc.manifest_verified = metrics.manifest_verified
    qc.hz_variance = metrics.hz_variance
    qc.dropped_frames = metrics.dropped_frames
    qc.frozen_frame_count = metrics.frozen_frame_count
    qc.alignment_score = metrics.alignment_score
    qc.mean_jerk = metrics.mean_jerk
    qc.max_jerk = metrics.max_jerk
    qc.mean_action_norm = metrics.mean_action_norm
    qc.max_action_norm = metrics.max_action_norm
    qc.idle_frame_count = metrics.idle_frame_count
    qc.start_state = metrics.start_state
    qc.end_state = metrics.end_state
    qc.video_frame_aligned = metrics.video_frame_aligned
    qc.video_frame_count = metrics.video_frame_count
    qc.parquet_frame_count = metrics.parquet_frame_count
    qc.notes = metrics.notes
    qc.auto_checked_at = datetime.now(timezone.utc)

    logger.info("Recheck QC %s by %s: %s", qc.id, user_email, qc.status)

    return qc
