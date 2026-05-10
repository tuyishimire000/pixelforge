"""Ego data service routes: dataset and episode CRUD, segments, internal sync."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.infrastructure.r2 import get_ego_r2_bucket_name
from core.domains.user.middleware import get_current_user, require_role, require_worker_secret
from core.models import EgoEpisode, User
from core.repository import EgoDatasetRepo, EgoEpisodeRepo, EgoSegmentRepo, StationRepo
from core.domains.ego_segment.model import EgoSegment
from core.domains.ego_dataset.schema import EgoDatasetCreate, EgoDatasetResponse, EgoDatasetUpdate
from core.domains.ego_episode.schema import (
    EgoEpisodeListItem,
    EgoEpisodeResponse,
    PaginatedEgoEpisodes,
)
from services.ego.storage import get_ego_dataset_r2_bucket
from core.domains.ego_segment.schema import EgoSegmentResponse

from services.ego.showcase import router as showcase_router

router = APIRouter(tags=["ego"])
router.include_router(showcase_router)


# ---------------------------------------------------------------------------
# Datasets
# ---------------------------------------------------------------------------


@router.get("/datasets", response_model=list[EgoDatasetResponse])
async def list_datasets(
    facility_id: str | None = None,
    dataset_status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    datasets, _total = await EgoDatasetRepo.list_paginated(
        db, facility_id=facility_id, status=dataset_status, page=page, page_size=page_size,
    )
    return datasets


@router.post("/datasets", response_model=EgoDatasetResponse, status_code=201)
async def create_dataset(
    body: EgoDatasetCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    payload = body.model_dump()
    payload["s3_bucket"] = get_ego_r2_bucket_name(payload.get("s3_bucket"))
    dataset = await EgoDatasetRepo.create(
        db,
        collector_id=user.id,
        **payload,
    )
    await db.commit()
    return dataset


@router.get("/datasets/{dataset_id}", response_model=EgoDatasetResponse)
async def get_dataset(
    dataset_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    dataset = await EgoDatasetRepo.get(db, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Ego dataset not found")
    return dataset


@router.patch("/datasets/{dataset_id}", response_model=EgoDatasetResponse)
async def update_dataset(
    dataset_id: str,
    body: EgoDatasetUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    updates = body.model_dump(exclude_unset=True)
    dataset = await EgoDatasetRepo.update(db, dataset_id, **updates)
    if not dataset:
        raise HTTPException(status_code=404, detail="Ego dataset not found")
    await db.commit()
    return dataset


# ---------------------------------------------------------------------------
# Device-facing endpoints (ego station auth)
# ---------------------------------------------------------------------------


@router.get("/my/datasets", response_model=list[EgoDatasetResponse])
async def list_my_datasets(
    station_id: str = Query(..., description="Station ID of the requesting ego device"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Return ego datasets assigned to this ego station.

    Requires operator Bearer auth (operator must be logged in on the device).
    Filters EgoDatasets by station_id (assignment target).
    """
    station = await StationRepo.get(db, station_id)
    if not station or station.station_type != "ego":
        raise HTTPException(status_code=404, detail="Ego station not found")

    datasets, _total = await EgoDatasetRepo.list_paginated(
        db, station_id=station_id, status="active", page=1, page_size=100,
    )
    return datasets


# ---------------------------------------------------------------------------
# Episodes
# ---------------------------------------------------------------------------


@router.get("/datasets/{dataset_id}/episodes", response_model=list[EgoEpisodeResponse])
async def list_episodes(
    dataset_id: str,
    episode_status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    dataset = await EgoDatasetRepo.get(db, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Ego dataset not found")
    episodes, _total = await EgoEpisodeRepo.list_by_dataset(
        db, dataset_id, status=episode_status, page=page, page_size=page_size,
    )
    return episodes


@router.get("/episodes", response_model=PaginatedEgoEpisodes)
async def list_global_episodes(
    dataset_id: str | None = None,
    episode_status: str | None = None,
    proxy_status: str | None = None,
    has_segments: bool | None = None,
    search: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Cross-dataset episode listing with filters and pagination."""
    episodes, total = await EgoEpisodeRepo.list_global(
        db,
        dataset_id=dataset_id,
        status=episode_status,
        proxy_status=proxy_status,
        has_segments=has_segments,
        search=search,
        page=page,
        page_size=page_size,
    )
    if not episodes:
        return PaginatedEgoEpisodes(items=[], total=total, page=page, page_size=page_size)

    # Batch-enrich: dataset names
    ep_dataset_ids = list({ep.dataset_id for ep in episodes})
    from core.domains.ego_dataset.model import EgoDataset
    ds_rows = (
        await db.execute(
            select(EgoDataset.id, EgoDataset.name).where(EgoDataset.id.in_(ep_dataset_ids))
        )
    ).all()
    ds_names = {row[0]: row[1] for row in ds_rows}

    # Batch-enrich: segment counts
    ep_ids = [ep.id for ep in episodes]
    seg_counts_rows = (
        await db.execute(
            select(EgoSegment.episode_id, func.count(EgoSegment.id))
            .where(EgoSegment.episode_id.in_(ep_ids))
            .group_by(EgoSegment.episode_id)
        )
    ).all()
    seg_counts = {row[0]: row[1] for row in seg_counts_rows}

    items = [
        EgoEpisodeListItem(
            **EgoEpisodeResponse.model_validate(ep).model_dump(),
            dataset_name=ds_names.get(ep.dataset_id),
            segment_count=seg_counts.get(ep.id, 0),
        )
        for ep in episodes
    ]
    return PaginatedEgoEpisodes(items=items, total=total, page=page, page_size=page_size)


# ---------------------------------------------------------------------------
# Standalone segment review (auto-claim + save/reject + stats)
# ---------------------------------------------------------------------------


class ReviewRejectRequest(BaseModel):
    notes: str | None = None


@router.post("/review/claim")
async def claim_review_episode(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Atomically claim the next episode for segment review.

    Returns the claimed episode with a presigned proxy URL, or 204 if
    the queue is empty.
    """
    episode = await EgoEpisodeRepo.claim_next_for_review(db, user.id)
    if not episode:
        remaining = await EgoEpisodeRepo.count_review_queue(db, reviewer_id=user.id)
        return {"episode": None, "remaining": remaining}

    await db.commit()
    await db.refresh(episode)

    # Presign the proxy video
    from core.infrastructure.r2 import R2Client
    r2 = R2Client()
    bucket = await get_ego_dataset_r2_bucket(db, episode.dataset_id)
    video_url = None
    if episode.proxy_video_key:
        video_url = r2.proxy_url(episode.proxy_video_key, bucket=bucket)

    remaining = await EgoEpisodeRepo.count_review_queue(db, reviewer_id=user.id)

    return {
        "episode": EgoEpisodeResponse.model_validate(episode).model_dump(),
        "video_url": video_url,
        "remaining": remaining,
    }


@router.post("/review/pre-claim")
async def pre_claim_next_review_episode(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Claim the next episode ahead of time so the frontend can prefetch
    its video while the reviewer works on the current one.

    Returns the full claim response (episode + presigned URL) or nulls
    if the queue is empty.
    """
    episode = await EgoEpisodeRepo.claim_next_for_review(db, user.id)
    if not episode:
        return {"episode": None, "video_url": None, "remaining": await EgoEpisodeRepo.count_review_queue(db, reviewer_id=user.id)}

    await db.commit()
    await db.refresh(episode)

    from core.infrastructure.r2 import R2Client
    r2 = R2Client()
    bucket = await get_ego_dataset_r2_bucket(db, episode.dataset_id)
    video_url = None
    if episode.proxy_video_key:
        video_url = r2.proxy_url(episode.proxy_video_key, bucket=bucket)

    remaining = await EgoEpisodeRepo.count_review_queue(db, reviewer_id=user.id)

    return {
        "episode": EgoEpisodeResponse.model_validate(episode).model_dump(),
        "video_url": video_url,
        "remaining": remaining,
    }


class SaveReviewSegmentsRequest(BaseModel):
    intervals: list[dict[str, float]]  # [{ "start_s": float, "end_s": float }, ...]


@router.post("/review/{episode_id}/save")
async def save_review_segments(
    episode_id: str,
    body: SaveReviewSegmentsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Save segments for a claimed episode. Marks QC as passed and advances."""
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")
    if episode.qc_reviewer_id and episode.qc_reviewer_id != user.id:
        raise HTTPException(status_code=403, detail="Episode is claimed by another reviewer")
    if not episode.s3_key:
        raise HTTPException(status_code=400, detail="Episode has no s3_key")

    from core.domains.ego_episode.lifecycle import validate_ego_qc_transition
    try:
        validate_ego_qc_transition(episode.qc_status, "passed")
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

    segments = []
    for iv in body.intervals:
        start_s = float(iv.get("start_s", 0.0))
        end_s = float(iv.get("end_s", 0.0))
        if end_s <= start_s:
            continue
        segment = await EgoSegmentRepo.create(
            db,
            episode_id=episode_id,
            dataset_id=episode.dataset_id,
            start_s=start_s,
            end_s=end_s,
            duration_s=end_s - start_s,
            status="pending",
        )
        segments.append(segment)

    if not segments:
        raise HTTPException(status_code=400, detail="No valid intervals provided")

    await EgoEpisodeRepo.update(
        db, episode_id,
        qc_status="passed",
        qc_reviewer_id=user.id,
        qc_reviewed_at=datetime.now(timezone.utc),
    )
    await db.commit()

    return {
        "segments_created": len(segments),
        "episode_id": episode_id,
    }


@router.post("/review/{episode_id}/reject")
async def reject_review_episode(
    episode_id: str,
    body: ReviewRejectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Reject an episode during standalone segment review."""
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")
    if episode.qc_reviewer_id and episode.qc_reviewer_id != user.id:
        raise HTTPException(status_code=403, detail="Episode is claimed by another reviewer")

    from core.domains.ego_episode.lifecycle import validate_ego_qc_transition
    try:
        validate_ego_qc_transition(episode.qc_status, "rejected")
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

    await EgoEpisodeRepo.update(
        db, episode_id,
        qc_status="rejected",
        qc_notes=body.notes,
        qc_reviewer_id=user.id,
        qc_reviewed_at=datetime.now(timezone.utc),
    )
    await db.commit()

    return {"episode_id": episode_id, "status": "rejected"}


@router.get("/review/stats")
async def get_review_stats(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Per-reviewer segment review productivity stats."""
    stats = await EgoEpisodeRepo.get_reviewer_stats(db)
    remaining = await EgoEpisodeRepo.count_review_queue(db, reviewer_id=_user.id)
    return {"reviewers": stats, "remaining": remaining}


@router.get("/review/my-progress")
async def get_my_review_progress(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Current user's review session progress with productivity metrics."""
    progress = await EgoEpisodeRepo.get_my_review_progress(db, user.id)
    progress["remaining"] = await EgoEpisodeRepo.count_review_queue(db, reviewer_id=user.id)
    return progress


@router.get("/review/queue", response_model=PaginatedEgoEpisodes)
async def list_review_queue(
    dataset_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Episodes needing segment review (uploaded + proxy ready + no segments)."""
    episodes, total = await EgoEpisodeRepo.list_review_queue(
        db, dataset_id=dataset_id, page=page, page_size=page_size,
    )
    if not episodes:
        return PaginatedEgoEpisodes(items=[], total=total, page=page, page_size=page_size)

    ep_dataset_ids = list({ep.dataset_id for ep in episodes})
    from core.domains.ego_dataset.model import EgoDataset
    ds_rows = (
        await db.execute(
            select(EgoDataset.id, EgoDataset.name).where(EgoDataset.id.in_(ep_dataset_ids))
        )
    ).all()
    ds_names = {row[0]: row[1] for row in ds_rows}

    items = [
        EgoEpisodeListItem(
            **EgoEpisodeResponse.model_validate(ep).model_dump(),
            dataset_name=ds_names.get(ep.dataset_id),
            segment_count=0,
        )
        for ep in episodes
    ]
    return PaginatedEgoEpisodes(items=items, total=total, page=page, page_size=page_size)


@router.get("/episodes/{episode_id}", response_model=EgoEpisodeResponse)
async def get_episode(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Ego episode not found")
    return episode


class RejectEpisodeRequest(BaseModel):
    notes: str | None = None


@router.post("/episodes/{episode_id}/reject", response_model=EgoEpisodeResponse)
async def reject_episode(
    episode_id: str,
    body: RejectEpisodeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Reject an episode during segment review (marks as QC rejected)."""
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Ego episode not found")

    from core.domains.ego_episode.lifecycle import validate_ego_qc_transition
    try:
        validate_ego_qc_transition(episode.qc_status, "rejected")
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

    episode = await EgoEpisodeRepo.update(
        db, episode_id,
        qc_status="rejected",
        qc_notes=body.notes,
        qc_reviewer_id=user.id,
        qc_reviewed_at=datetime.now(timezone.utc),
    )
    await db.commit()
    return episode


@router.get("/episodes/{episode_id}/presign")
async def get_presigned_url(
    episode_id: str,
    video_type: str = Query("proxy", description="'proxy', 'browse', or 'raw'"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Generate presigned URL for episode video playback or download."""
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Ego episode not found")

    if video_type == "browse":
        key = episode.browse_proxy_key
    elif video_type == "proxy":
        key = episode.proxy_video_key
    else:
        key = episode.s3_key
    if not key:
        raise HTTPException(status_code=404, detail=f"No {video_type} video available")

    from core.infrastructure.r2 import R2Client
    r2 = R2Client()
    bucket = await get_ego_dataset_r2_bucket(db, episode.dataset_id)
    url = r2.proxy_url(key, bucket=bucket)
    return {"url": url, "key": key, "type": video_type}


class ExtractSegmentsRequest(BaseModel):
    intervals: list[dict[str, float]]  # [{ "start_s": float, "end_s": float }, ...]


@router.post("/episodes/{episode_id}/extract-segments", response_model=list[EgoSegmentResponse], status_code=201)
async def extract_segments(
    episode_id: str,
    body: ExtractSegmentsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Create EgoSegment records for selected intervals. Workers pick them up via claiming."""
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")
    if not episode.s3_key:
        raise HTTPException(status_code=400, detail="Episode has no s3_key")

    dataset = await EgoDatasetRepo.get(db, episode.dataset_id)
    if dataset and dataset.status != "approved":
        raise HTTPException(
            status_code=400,
            detail=f"Dataset must be approved for processing (status={dataset.status})",
        )

    segments = []
    for iv in body.intervals:
        start_s = float(iv.get("start_s", 0.0))
        end_s = float(iv.get("end_s", 0.0))
        if end_s <= start_s:
            continue
        segment = await EgoSegmentRepo.create(
            db,
            episode_id=episode_id,
            dataset_id=episode.dataset_id,
            start_s=start_s,
            end_s=end_s,
            duration_s=end_s - start_s,
            status="pending",
        )
        segments.append(segment)

    # Extracting segments = implicit QC approval
    await EgoEpisodeRepo.update(
        db, episode_id,
        qc_status="passed",
        qc_reviewer_id=user.id,
        qc_reviewed_at=datetime.now(timezone.utc),
    )
    await db.commit()

    return segments


@router.get("/episodes/{episode_id}/segments", response_model=list[EgoSegmentResponse])
async def list_episode_segments(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List all segments extracted from an episode."""
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        raise HTTPException(status_code=404, detail="Ego episode not found")
    return await EgoSegmentRepo.list_by_episode(db, episode_id)


_SEGMENT_OUTPUT_FIELDS = {
    "overlay": "overlay_key",
    "clean": "clean_key",
    "hamer": "hamer_key",
    "rrd": "rrd_key",
}


@router.get("/segments/{segment_id}/presign")
async def get_segment_output_presign(
    segment_id: str,
    output_type: str = Query("overlay", description="'overlay', 'clean', 'hamer', or 'rrd'"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Generate presigned URL for a segment output (overlay, clean, hamer, or rrd)."""
    field = _SEGMENT_OUTPUT_FIELDS.get(output_type)
    if not field:
        raise HTTPException(status_code=400, detail=f"Invalid output_type: {output_type}")

    segment = await EgoSegmentRepo.get(db, segment_id)
    if not segment:
        raise HTTPException(status_code=404, detail="Segment not found")

    key = getattr(segment, field, None)
    if not key:
        raise HTTPException(status_code=404, detail=f"Segment has no {output_type} output")

    # Overlays live in the output bucket; all other assets in the ego bucket.
    from core.infrastructure.config import settings
    from core.infrastructure.r2 import R2Client
    if output_type == "overlay" and settings.r2_ego_output_bucket_name:
        bucket = settings.r2_ego_output_bucket_name
    else:
        bucket = await get_ego_dataset_r2_bucket(db, segment.dataset_id)
    r2 = R2Client()
    url = r2.proxy_url(key, bucket=bucket)
    return {"url": url, "key": key, "type": output_type}


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


class DatasetPriorityRequest(BaseModel):
    dataset_ids: list[str]


@router.patch("/datasets/priority")
async def update_dataset_review_priority(
    body: DatasetPriorityRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Set review priority for ego datasets based on ordered list. First item = highest priority."""
    for idx, dataset_id in enumerate(body.dataset_ids):
        priority = len(body.dataset_ids) - idx
        await EgoDatasetRepo.update(db, dataset_id, review_priority=priority)
    await db.commit()
    return {"updated": len(body.dataset_ids)}


@router.get("/stats")
async def get_ego_stats(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Aggregate ego data stats for dashboard."""
    dataset_stats = await EgoDatasetRepo.get_stats(db)
    episode_status_counts = await EgoEpisodeRepo.count_by_episode_status(db)
    proxy_status_counts = await EgoEpisodeRepo.count_by_proxy_status(db)
    return {
        **dataset_stats,
        "total_hours": dataset_stats["total_duration_s"] / 3600,
        "episode_status_counts": episode_status_counts,
        "proxy_status_counts": proxy_status_counts,
    }


# ---------------------------------------------------------------------------
# Pipeline status (dashboard)
# ---------------------------------------------------------------------------


@router.get("/pipeline/status")
async def get_pipeline_status(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Pipeline overview for the dashboard: segment stages and output counts."""

    # Segment pipeline stage distribution
    seg_stages = await db.execute(
        select(
            EgoSegment.status,
            func.count(EgoSegment.id),
        )
        .group_by(EgoSegment.status)
    )
    segment_stages = {row[0]: row[1] for row in seg_stages}

    # Segments with pipeline output keys
    seg_outputs = await db.execute(
        select(
            func.count(case((EgoSegment.clean_key.isnot(None), 1))).label("has_clean"),
            func.count(case((EgoSegment.hamer_key.isnot(None), 1))).label("has_hamer"),
            func.count(case((EgoSegment.rrd_key.isnot(None), 1))).label("has_rrd"),
            func.count(case((EgoSegment.overlay_key.isnot(None), 1))).label("has_overlay"),
        )
    )
    output_row = seg_outputs.one()

    # Requeue counts: only genuine error/stuck states. Segments that are
    # rrd_done but missing overlay get auto-requeued when launching RRD pods.
    requeue_counts = await db.execute(
        select(
            func.count(case((EgoSegment.status.in_(["hamer_error", "hamer_processing"]), 1))).label("requeue_hamer"),
            func.count(case((EgoSegment.status.in_(["rrd_error", "rrd_processing"]), 1))).label("requeue_rrd"),
        )
    )
    rq_row = requeue_counts.one()

    return {
        "segment_stages": segment_stages,
        "segment_outputs": {
            "has_clean": output_row.has_clean,
            "has_hamer": output_row.has_hamer,
            "has_rrd": output_row.has_rrd,
            "has_overlay": output_row.has_overlay,
        },
        "requeue_counts": {
            "hamer": rq_row.requeue_hamer,
            "rrd": rq_row.requeue_rrd,
        },
    }


# ---------------------------------------------------------------------------
# Re-queue stuck / failed segments
# ---------------------------------------------------------------------------

@router.post("/segments/requeue")
async def requeue_segments(
    stage: str = Query(..., description="Pipeline stage to re-queue: hamer or rrd"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Reset failed/stuck segments so workers re-process them.

    - ``stage=hamer`` — re-queues segments in hamer_error or hamer_processing
      back to ``cropped`` so HaMeR workers pick them up.
    - ``stage=rrd`` — re-queues segments in rrd_error, rrd_processing, or
      rrd_done *only if they are missing an overlay*, back to ``hamer_done``.

    Completed segments (rrd_done with overlay) are never touched.
    """
    if stage == "hamer":
        conditions = EgoSegment.status.in_(["hamer_error", "hamer_processing"])
        to_status = "cropped"
        clear_cols = {"hamer_key": None, "rrd_key": None, "overlay_key": None}
    elif stage == "rrd":
        # Only requeue genuine error/stuck states. Segments that are rrd_done
        # but missing overlay are handled automatically by the launch endpoint.
        conditions = EgoSegment.status.in_(["rrd_error", "rrd_processing"])
        to_status = "hamer_done"
        clear_cols = {"rrd_key": None, "overlay_key": None}
    else:
        raise HTTPException(status_code=400, detail=f"Invalid stage: {stage}. Must be 'hamer' or 'rrd'")

    result = await db.execute(
        update(EgoSegment)
        .where(conditions)
        .values(status=to_status, **clear_cols)
    )
    count = result.rowcount
    await db.commit()

    return {"stage": stage, "requeued": count, "new_status": to_status}


# ---------------------------------------------------------------------------
# R2 discovery — seed episodes from bucket listing
# ---------------------------------------------------------------------------


@router.post("/discover-r2")
async def discover_r2_episodes(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Scan the ego R2 bucket for .egorec files not yet in the DB and seed them."""
    from services.ego.workflows import run_discover_r2
    return await run_discover_r2(db)



@router.post("/backfill-metadata")
async def backfill_metadata(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Backfill duration/fps/resolution for episodes missing metadata via .egorec range reads."""
    from services.ego.workflows import backfill_episode_metadata
    return await backfill_episode_metadata(db)


# ---------------------------------------------------------------------------
# Internal sync endpoints (facility-mediated + Pi uploader)
# ---------------------------------------------------------------------------


@router.post("/internal/discover-r2")
async def internal_discover_r2(
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_worker_secret),
):
    """Trigger R2 discovery from automated uploader (Pi daemon, cron, etc.)."""
    from services.ego.workflows import run_discover_r2
    return await run_discover_r2(db)


@router.post("/internal/dataset-sync", status_code=201)
async def sync_dataset(
    body: dict,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_worker_secret),
):
    """Receive dataset creation from facility cloud sync."""
    payload = body.get("payload", body)

    # Idempotent: check if dataset already exists by name + facility
    existing = await EgoDatasetRepo.list(
        db, name=payload.get("name"), facility_id=payload.get("facility_id"),
    )
    if existing:
        return {"id": existing[0].id, "status": "already_exists"}

    dataset = await EgoDatasetRepo.create(
        db,
        name=payload["name"],
        description=payload.get("description"),
        tags=payload.get("tags"),
        facility_id=payload.get("facility_id"),
        device_id=payload.get("device_id"),
        s3_bucket=get_ego_r2_bucket_name(payload.get("s3_bucket")),
        s3_prefix=payload.get("s3_prefix"),
        extra_metadata=payload.get("metadata"),
    )
    await db.commit()
    return {"id": dataset.id, "status": "created"}


@router.post("/internal/episode-sync", status_code=201)
async def sync_episode(
    body: dict,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_worker_secret),
):
    """Receive episode upload notification from facility cloud sync."""
    payload = body.get("payload", body)

    # Reject pipeline-output keys (cropped segments, HaMeR results, etc.)
    s3_key = payload.get("s3_key")
    _PIPELINE_PREFIXES = ("clean/", "hamer/", "previews/", "rrd/")
    if s3_key and any(s3_key.startswith(p) for p in _PIPELINE_PREFIXES):
        raise HTTPException(
            status_code=422,
            detail=f"s3_key '{s3_key}' is a pipeline output, not a raw episode",
        )

    # Idempotent: check by s3_key
    if s3_key:
        existing = await EgoEpisodeRepo.list(db, s3_key=s3_key)
        if existing:
            return {"id": existing[0].id, "status": "already_exists"}

    episode = await EgoEpisodeRepo.create(
        db,
        dataset_id=payload["dataset_id"],
        filename=payload["filename"],
        session_name=payload.get("session_name"),
        status=payload.get("status", "uploaded"),
        frame_count=payload.get("frame_count", 0),
        duration_s=payload.get("duration_s", 0.0),
        resolution_w=payload.get("resolution_w"),
        resolution_h=payload.get("resolution_h"),
        fps=payload.get("fps"),
        file_size_bytes=payload.get("file_size_bytes"),
        sha256=payload.get("sha256"),
        s3_key=s3_key,
        recorded_at=payload.get("recorded_at"),
        camera_serial=payload.get("camera_serial"),
        has_depth=payload.get("has_depth", True),
        has_imu=payload.get("has_imu", False),
        intrinsics=payload.get("intrinsics"),
    )
    await db.commit()

    # Update dataset denormalized counts
    stats = await EgoEpisodeRepo.get_dataset_episode_stats(db, payload["dataset_id"])
    await EgoDatasetRepo.update(
        db, payload["dataset_id"],
        episode_count=stats["episode_count"],
        total_duration_s=stats["total_duration_s"],
        total_size_bytes=stats["total_size_bytes"],
    )
    await db.commit()

    return {"id": episode.id, "status": "created"}


# ---------------------------------------------------------------------------
# RunPod Pod Management
# ---------------------------------------------------------------------------


class LaunchPodsRequest(BaseModel):
    component: str  # extract, crop, hamer, rrd
    pods: int = 2
    workers: int = 6


@router.post("/pods/launch")
async def launch_pods_endpoint(
    body: LaunchPodsRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Launch RunPod worker pods for a pipeline component.

    For RRD pods, automatically requeues rrd_done segments that are missing
    overlays back to hamer_done so workers pick them up.
    """
    from services.ego.runpod_pods import launch_pods, RunPodError

    requeued = 0
    if body.component == "rrd":
        # Auto-requeue: rrd_done without overlay → hamer_done
        result = await db.execute(
            update(EgoSegment)
            .where(
                (EgoSegment.status == "rrd_done")
                & (EgoSegment.overlay_key.is_(None))
            )
            .values(status="hamer_done", rrd_key=None, overlay_key=None)
        )
        requeued = result.rowcount
        await db.commit()

    try:
        result = await launch_pods(body.component, body.pods, body.workers)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RunPodError as e:
        raise HTTPException(status_code=503, detail=str(e))

    if requeued:
        result["requeued"] = requeued
    return result


@router.get("/pods")
async def list_pods_endpoint(
    _user: User = Depends(require_role("manager", "admin")),
):
    """List running ego worker pods."""
    from services.ego.runpod_pods import list_ego_pods, RunPodError

    try:
        pods = await list_ego_pods()
    except RunPodError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return {"pods": pods}


class StopPodsRequest(BaseModel):
    component: str | None = None


@router.post("/pods/stop")
async def stop_pods_endpoint(
    body: StopPodsRequest,
    _user: User = Depends(require_role("manager", "admin")),
):
    """Terminate ego worker pods, optionally filtered by component."""
    from services.ego.runpod_pods import stop_pods, RunPodError

    try:
        terminated = await stop_pods(body.component)
    except RunPodError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return {"terminated": terminated}
