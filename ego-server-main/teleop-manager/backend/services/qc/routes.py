"""QC service routes: QC results CRUD, presigned video URLs, collection stats, recheck."""
import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import (
    resolve_s3_for_upload,
    settings,
)
from core.infrastructure.s3 import async_discover_camera_videos
from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.qc.schema import (
    QcCollectionStatsResponse,
    QcCreate,
    QcMetricStats,
    QcResponse,
    QcUpdate,
)
from services.qc.workflows import (
    compute_collection_stats,
    compute_task_summary,
    enrich_qc_response,
    run_qc_recheck,
    update_qc_result,
)
from core.repository import (
    DatasetUploadRepo,
    EpisodeRepo,
    QcAssignmentRepo,
    QcResultRepo,
    TaskRepo,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["qc"])


class TaskPriorityRequest(BaseModel):
    task_ids: list[str]


@router.patch("/tasks/priority")
async def update_task_review_priority(
    body: TaskPriorityRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Set review priority for tasks based on ordered list. First item = highest priority."""
    for idx, task_id in enumerate(body.task_ids):
        priority = len(body.task_ids) - idx
        await TaskRepo.update(db, task_id, review_priority=priority)
    await db.commit()
    return {"updated": len(body.task_ids)}


@router.get("/tasks/summary")
async def qc_task_summary(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get QC summary grouped by task -- counts per status, pass rate (human-reviewed only)."""
    return await compute_task_summary(db)


@router.post("", response_model=QcResponse, status_code=status.HTTP_201_CREATED)
async def create_qc_result(
    body: QcCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    qc = await QcResultRepo.create(db, **body.model_dump())
    await db.commit()
    await db.refresh(qc)
    return qc


@router.get("/queue", response_model=list[QcResponse])
async def list_qc_results(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
    qc_status: str | None = Query(None, alias="status"),
    collection_id: str | None = Query(None),
    task_id: str | None = Query(None),
    assigned_to_me: bool = Query(False),
):
    rows = await QcResultRepo.list_queue_with_context(
        db,
        qc_status=qc_status,
        collection_id=collection_id,
        task_id=task_id,
        assigned_to_me=assigned_to_me,
        user_id=_user.id,
        user_role=_user.role,
    )
    return [enrich_qc_response(qc, ep, coll, task) for qc, ep, coll, task in rows]


@router.get("/my-assignments")
async def my_qc_assignments(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    collection_id: str | None = Query(None),
):
    """Get QC assignments for the current user."""
    rows = await QcAssignmentRepo.list_with_context_for_user(
        db, user.id, collection_id=collection_id,
    )
    return [
        {
            "id": assignment.id,
            "collection_id": assignment.collection_id,
            "collection_name": task.name if coll.name == "__qc_reviewers__" else coll.name,
            "task_id": task.id,
            "task_name": task.name,
            "qc_result_id": assignment.qc_result_id,
            "reviewer_id": assignment.reviewer_id,
            "status": assignment.status,
            "assigned_at": assignment.assigned_at.isoformat() if assignment.assigned_at else None,
            "reviewed_at": assignment.reviewed_at.isoformat() if assignment.reviewed_at else None,
            "episode_id": episode.id,
            "episode_index": episode.episode_index,
            "qc_status": qc.status,
        }
        for assignment, qc, episode, coll, task in rows
    ]


@router.get("/collection/{collection_id}/stats", response_model=QcCollectionStatsResponse)
async def get_collection_stats(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Compute aggregate QC stats for all episodes in a collection."""
    stats = await compute_collection_stats(db, collection_id)

    resp = QcCollectionStatsResponse(
        collection_id=collection_id,
        episode_count=stats.get("episode_count", 0),
    )

    metric_fields = [
        "hz_variance", "alignment_score", "dropped_frames", "frozen_frame_count",
        "mean_jerk", "max_jerk", "mean_action_norm", "max_action_norm", "idle_frame_count",
    ]
    for field in metric_fields:
        if field in stats:
            setattr(resp, field, QcMetricStats(**stats[field]))

    if "duration_secs" in stats:
        resp.duration_secs = QcMetricStats(**stats["duration_secs"])
    if "mean_start_state" in stats:
        resp.mean_start_state = stats["mean_start_state"]
    if "mean_end_state" in stats:
        resp.mean_end_state = stats["mean_end_state"]

    return resp


# ---------------------------------------------------------------------------
# Queue-based review: claim / pre-claim / progress
# ---------------------------------------------------------------------------

async def _build_claim_response(
    db: AsyncSession, user: User,
) -> dict:
    """Shared logic for claim and pre-claim endpoints."""
    claimed = await QcResultRepo.claim_next_for_review(db, user.id)
    if claimed is None:
        remaining = await QcResultRepo.count_review_queue(db, user.id)
        return {"qc_result": None, "cameras": None, "remaining": remaining}

    qc = claimed["qc_result"]
    episode = claimed["episode"]
    enriched = enrich_qc_response(qc, episode, claimed["collection"], claimed["task"])

    # Presign camera videos (reuse logic from get_camera_videos)
    cameras: list[dict] = []
    upload = await DatasetUploadRepo.get_verified_for_episode(db, episode.id)
    if upload and upload.s3_prefix:
        try:
            internal_cfg, bucket = await resolve_s3_for_upload(db, upload)
            found = await async_discover_camera_videos(
                internal_cfg, bucket, upload.s3_prefix, episode.episode_index,
            )
            from core.infrastructure.r2 import R2Client
            r2 = R2Client()
            for c in found:
                cameras.append({
                    "name": c["name"],
                    "key": c["key"],
                    "url": r2.proxy_url(c["s3_key"], bucket=bucket),
                    "expires_in": settings.r2_proxy_token_ttl_seconds,
                })
        except Exception:
            logger.exception("Failed to presign cameras for claim (qc=%s)", qc.id)

    await db.commit()
    remaining = await QcResultRepo.count_review_queue(db, user.id)
    return {"qc_result": enriched, "cameras": cameras, "remaining": remaining}


@router.post("/review/claim")
async def claim_qc_for_review(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Claim the next QC item from the review queue."""
    return await _build_claim_response(db, user)


@router.post("/review/pre-claim")
async def pre_claim_qc_for_review(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Pre-claim the next QC item for prefetching."""
    return await _build_claim_response(db, user)


@router.get("/review/my-progress")
async def get_my_qc_review_progress(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Get the current user's QC review progress stats."""
    progress = await QcResultRepo.get_my_review_progress(db, user.id)
    progress["remaining"] = await QcResultRepo.count_review_queue(db, user.id)
    return progress


@router.get("/{qc_id}", response_model=QcResponse)
async def get_qc_result(
    qc_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    ctx = await QcResultRepo.get_with_context(db, qc_id)
    if ctx is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="QC result not found")
    return enrich_qc_response(ctx["qc_result"], ctx["episode"], ctx["collection"], ctx["task"])


@router.get("/{qc_id}/proxy-video-url")
async def get_proxy_video_url(
    qc_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Generate a streaming URL for the QC proxy video preview."""
    qc = await QcResultRepo.get(db, qc_id)
    if qc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="QC result not found")
    if not qc.proxy_video_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No proxy video for this QC result")

    from core.infrastructure.r2 import R2Client
    r2 = R2Client()
    url = r2.proxy_url(qc.proxy_video_key, bucket=settings.r2_bucket_name)
    return {"url": url, "expires_in": settings.r2_proxy_token_ttl_seconds}


@router.get("/{qc_id}/camera-videos")
async def get_camera_videos(
    qc_id: str,
    cameras_filter: list[str] | None = Query(None, alias="cameras"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Discover per-camera LeRobot videos in S3 and return presigned URLs.

    Query params:
        cameras: optional list of camera short-names to presign (e.g. ?cameras=cam_high).
                 Cameras not in this list are returned with url=null so the frontend
                 knows they exist and can request them on demand. If omitted, all
                 cameras are presigned (backwards-compatible).
    """
    qc = await QcResultRepo.get(db, qc_id)
    if qc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="QC result not found")

    episode = await EpisodeRepo.get(db, qc.episode_id)
    if episode is None:
        return {"cameras": []}

    upload = await DatasetUploadRepo.get_verified_for_episode(db, episode.id)
    if not upload or not upload.s3_prefix:
        return {"cameras": []}

    internal_cfg, bucket = await resolve_s3_for_upload(db, upload)

    try:
        found = await async_discover_camera_videos(internal_cfg, bucket, upload.s3_prefix, episode.episode_index)
    except Exception:
        logger.exception("Failed to list camera videos for QC %s", qc_id)
        return {"cameras": []}

    from core.infrastructure.r2 import R2Client
    r2 = R2Client()
    requested = set(cameras_filter) if cameras_filter is not None else None
    cameras = []
    for c in found:
        should_presign = requested is None or c["name"] in requested
        cameras.append({
            "name": c["name"],
            "key": c["key"],
            "url": r2.proxy_url(c["s3_key"], bucket=bucket) if should_presign else None,
            "expires_in": settings.r2_proxy_token_ttl_seconds if should_presign else None,
        })
    return {"cameras": cameras}


@router.patch("/{qc_id}", response_model=QcResponse)
async def update_qc_result_endpoint(
    qc_id: str,
    body: QcUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    row = await QcResultRepo.get_with_episode(db, qc_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="QC result not found")
    qc, episode = row

    if episode.operator_id == _user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You cannot review your own episodes")

    updates = body.model_dump(exclude_unset=True)

    # Auto-set reviewer_id and reviewed_at on approve/reject
    if updates.get("status") in ("approved", "rejected"):
        from datetime import datetime, timezone
        if "reviewer_id" not in updates:
            updates["reviewer_id"] = _user.id
        if "reviewed_at" not in updates:
            updates["reviewed_at"] = datetime.now(timezone.utc)

    try:
        await update_qc_result(db, qc, episode, updates)
    except ValueError as e:
        msg = str(e)
        if "cannot be updated" in msg.lower():
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)

    await db.commit()
    await db.refresh(qc)
    return qc


@router.post("/{qc_id}/recheck", response_model=QcResponse)
async def recheck_qc_result(
    qc_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Re-run QC analysis on an existing result. Manager/admin only."""
    qc = await QcResultRepo.get(db, qc_id)
    if qc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="QC result not found")

    try:
        await run_qc_recheck(db, qc, user.email)
    except ValueError as e:
        msg = str(e)
        if "not found" in msg.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        if "cannot recheck" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)
    except RuntimeError as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))

    await db.commit()
    await db.refresh(qc)
    return qc
