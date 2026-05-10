"""Episodes service routes: CRUD with state machine enforcement and S3 presigning."""
import asyncio
import logging
import time
from pathlib import Path

import pyarrow.parquet as pq
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import (
    resolve_s3_for_upload,
    settings,
)
from core.infrastructure.s3 import (
    async_discover_camera_videos,
    async_list_objects,
    _get_cached_client,
)
from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.episode.schema import CameraRenameRequest, EpisodeCreate, EpisodeReassign, EpisodeUpdate, EpisodeResponse
from core.domains.episode.lifecycle import complete_episode, create_episode, discard_episode, reassign_episode
from core.rules.state_machines import EPISODE_TRANSITIONS, validate_transition
from core.repository import CollectionRepo, DatasetUploadRepo, EpisodeRepo, TaskRepo

logger = logging.getLogger(__name__)

router = APIRouter(tags=["episodes"])


@router.get("", response_model=list[EpisodeResponse])
async def list_episodes(
    collection_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    if collection_id:
        return await EpisodeRepo.list_by_collection(db, collection_id)
    return await EpisodeRepo.list(db)


@router.post("", response_model=EpisodeResponse, status_code=status.HTTP_201_CREATED)
async def create_episode_endpoint(
    body: EpisodeCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    data = body.model_dump(exclude_none=True)
    collection_id = data.pop("collection_id")

    try:
        episode = await create_episode(db, collection_id=collection_id, **data)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Episode already exists for this collection/index/station combination",
        )
    await db.refresh(episode)
    return episode


@router.get("/{episode_id}", response_model=EpisodeResponse)
async def get_episode(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")
    return episode


@router.get("/{episode_id}/camera-videos")
async def get_episode_camera_videos(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Discover per-camera LeRobot videos in S3 and return presigned URLs."""
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found"
        )

    upload = await DatasetUploadRepo.get_verified_for_episode(db, episode.id)
    if not upload or not upload.s3_prefix:
        return {"cameras": []}

    internal_cfg, bucket = await resolve_s3_for_upload(db, upload)

    try:
        found = await async_discover_camera_videos(internal_cfg, bucket, upload.s3_prefix, episode.episode_index)
    except Exception:
        logger.exception("Failed to list camera videos for episode %s", episode_id)
        return {"cameras": []}

    from core.infrastructure.r2 import R2Client
    from core.infrastructure.config import settings
    r2 = R2Client()
    cameras = [
        {
            "name": c["name"],
            "key": c["key"],
            "url": r2.proxy_url(c["s3_key"], bucket=bucket),
            "expires_in": settings.r2_proxy_token_ttl_seconds,
        }
        for c in found
    ]
    return {"cameras": cameras}


@router.patch("/{episode_id}", response_model=EpisodeResponse)
async def update_episode(
    episode_id: str,
    body: EpisodeUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")

    updates = body.model_dump(exclude_unset=True)

    if "status" in updates:
        try:
            validate_transition(episode.status, updates["status"], EPISODE_TRANSITIONS)
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    updatable_fields = {
        "status", "quality_score", "review_notes",
        "frame_count", "duration_secs", "parquet_path", "video_paths",
    }
    for field in updates:
        if field not in updatable_fields:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Field '{field}' cannot be updated via this endpoint",
            )

    updated = await EpisodeRepo.update(db, episode_id, **updates)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")

    # BaseRepo.update already does flush+refresh, so status-dependent side effects see the new state
    if "status" in updates:
        if updated.status == "discarded":
            await discard_episode(db, updated)
        elif updated.status == "completed":
            await complete_episode(db, updated)

    await db.commit()
    return updated


@router.post("/{episode_id}/rename-cameras", response_model=EpisodeResponse)
async def rename_cameras(
    episode_id: str,
    body: CameraRenameRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Rename cameras for a single episode (S3 videos, parquet columns, metadata)."""
    from core.workflows.camera_rename import rename_episode_cameras, validate_mappings

    # Validate mappings before doing any I/O
    effective = {k: v for k, v in body.mappings.items() if k != v}
    try:
        validate_mappings(effective)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")

    try:
        await rename_episode_cameras(db, episode_id, effective)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

    await db.commit()
    await db.refresh(episode)
    return episode


REASSIGNED_SENTINEL = "__reassigned__"


@router.post("/{episode_id}/reassign", response_model=EpisodeResponse)
async def reassign_episode_endpoint(
    episode_id: str,
    body: EpisodeReassign,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Reassign an episode to a different task's __reassigned__ collection."""
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")

    # Resolve source task
    source_collection = await CollectionRepo.get(db, episode.collection_id)
    if source_collection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source collection not found")
    if source_collection.task_id == body.target_task_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Episode already belongs to this task",
        )

    # Validate target task
    target_task = await TaskRepo.get(db, body.target_task_id)
    if target_task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target task not found")
    if target_task.is_archived:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot reassign to an archived task",
        )

    # Get or create the __reassigned__ sentinel collection on the target task
    sentinel = await CollectionRepo.get_sentinel(db, body.target_task_id, REASSIGNED_SENTINEL)
    if sentinel is None:
        sentinel = await CollectionRepo.create(
            db, task_id=body.target_task_id, name=REASSIGNED_SENTINEL,
            target_episodes=0, status="assigned",
        )

    try:
        await reassign_episode(db, episode, sentinel.id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )

    await db.commit()
    await db.refresh(episode)
    return episode


# ── Parquet cache ────────────────────────────────────────────

PARQUET_CACHE_DIR = Path("/tmp/parquet_cache")
PARQUET_CACHE_TTL = 3600  # 1 hour


def _cache_path(episode_id: str) -> Path:
    return PARQUET_CACHE_DIR / f"{episode_id}.parquet"


def _cache_is_valid(path: Path) -> bool:
    if not path.exists():
        return False
    return (time.time() - path.stat().st_mtime) < PARQUET_CACHE_TTL


async def _download_parquet(s3_config: dict, bucket: str, key: str, dest: Path) -> None:
    """Download a parquet file from S3 to a local cache path."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    client = _get_cached_client(s3_config)

    def _sync_download():
        client.download_file(bucket, key, str(dest))

    await asyncio.to_thread(_sync_download)


@router.get("/{episode_id}/parquet-data")
async def get_episode_parquet_data(
    episode_id: str,
    columns: str | None = Query(None, description="Comma-separated column names"),
    offset: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=5000),
    downsample: int = Query(1, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Read parquet data server-side and return as JSON for telemetry visualization."""
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")

    parquet_path = episode.parquet_path
    if not parquet_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Episode has no parquet_path",
        )

    # Resolve S3 config via the upload record (same pattern as camera-videos)
    upload = await DatasetUploadRepo.get_verified_for_episode(db, episode.id)
    if not upload or not upload.s3_prefix:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No completed upload found for episode",
        )

    s3_config, bucket = await resolve_s3_for_upload(db, upload)
    parquet_key = f"{upload.s3_prefix}/{parquet_path}"

    # Download with caching
    cached = _cache_path(episode_id)
    if not _cache_is_valid(cached):
        try:
            await _download_parquet(s3_config, bucket, parquet_key, cached)
        except Exception:
            logger.exception("Failed to download parquet for episode %s", episode_id)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to download parquet from storage",
            )

    # Read with pyarrow in a thread to avoid blocking
    def _read_parquet():
        table = pq.read_table(str(cached))
        schema = table.schema
        total_frames = table.num_rows

        # Classify columns
        all_column_names = [field.name for field in schema]
        numeric_columns = []
        image_columns = []

        for field in schema:
            type_str = str(field.type)
            if "binary" in type_str or "large_binary" in type_str:
                image_columns.append(field.name)
            elif field.name.startswith("observation.images."):
                image_columns.append(field.name)
            elif "list" in type_str or "float" in type_str or "int" in type_str or "double" in type_str:
                numeric_columns.append(field.name)

        # Determine which columns to return data for
        requested = None
        if columns:
            requested = [c.strip() for c in columns.split(",")]
            # Only return numeric columns that were requested
            data_columns = [c for c in requested if c in numeric_columns]
        else:
            data_columns = numeric_columns

        # Apply offset, limit, downsample
        end = min(offset + limit * downsample, total_frames)
        indices = list(range(offset, end, downsample))
        if not indices:
            indices = []

        # Detect bimanual from observation.state
        is_bimanual = False
        fps = 30.0

        # Try to get fps from metadata
        metadata = table.schema.pandas_metadata if hasattr(table.schema, 'pandas_metadata') else None

        # Build column data
        result_columns = {}
        for col_name in data_columns:
            if col_name not in all_column_names:
                continue

            col = table.column(col_name)
            field = schema.field(col_name)
            type_str = str(field.type)

            if "list" in type_str:
                # List column (e.g., observation.state, action)
                raw_data = [col[i].as_py() for i in indices]
                dims = len(raw_data[0]) if raw_data else 0
                result_columns[col_name] = {
                    "type": type_str,
                    "dimensions": dims,
                    "data": raw_data,
                }
                # Detect bimanual from observation.state dimensions
                if col_name == "observation.state" and dims == 14:
                    is_bimanual = True
            else:
                # Scalar column (float, int, etc.)
                raw_data = [col[i].as_py() for i in indices]
                result_columns[col_name] = {
                    "type": type_str,
                    "dimensions": 1,
                    "data": raw_data,
                }

        # Try to detect fps from timestamp column
        if "timestamp" in all_column_names and total_frames >= 2:
            t0 = table.column("timestamp")[0].as_py()
            t1 = table.column("timestamp")[1].as_py()
            if t0 is not None and t1 is not None:
                dt = t1 - t0
                if dt > 0:
                    fps = round(1.0 / dt, 1)

        return {
            "episode_id": episode_id,
            "total_frames": total_frames,
            "fps": fps,
            "returned_frames": len(indices),
            "offset": offset,
            "columns": result_columns,
            "column_names": all_column_names,
            "numeric_columns": numeric_columns,
            "is_bimanual": is_bimanual,
        }

    try:
        result = await asyncio.to_thread(_read_parquet)
    except Exception:
        logger.exception("Failed to read parquet for episode %s", episode_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to read parquet data",
        )

    return result
