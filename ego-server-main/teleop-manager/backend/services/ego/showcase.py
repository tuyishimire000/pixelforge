"""Ego showcase API — customer-facing catalog and presigned asset access.

Mounted at /api/v1/ego/showcase. Auth is via access codes (separate from
the main user JWT system). Admin endpoints use standard user auth.
"""

import asyncio
import hashlib
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow.parquet as pq
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import settings
from core.infrastructure.database import get_db
from core.domains.ego_showcase.model import EgoShowcaseAccess
from core.domains.ego_showcase.schema import (
    AdminEgoCatalogSummary,
    AdminEgoCategoryItem,
    AdminTeleopDatasetItem,
    ShowcaseAccessCreate,
    ShowcaseAccessCreated,
    ShowcaseAccessResponse,
    ShowcaseAuthRequest,
    ShowcaseAuthResponse,
    ShowcaseCatalogResponse,
    ShowcaseSegmentResponse,
    ShowcaseTeleopCatalog,
    ShowcaseTeleopDataset,
    ShowcaseTeleopDatasetDetail,
    ShowcaseTeleopEpisode,
)
from core.domains.ego_segment.model import EgoSegment
from core.domains.ego_dataset.model import EgoDataset
from core.domains.user.middleware import require_role
from core.models import User
from core.repository import EgoShowcaseAccessRepo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/showcase", tags=["ego-showcase"])

SHOWCASE_TOKEN_EXPIRE_HOURS = 24


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _create_showcase_token(access_id: str, customer_name: str) -> tuple[str, int]:
    """Create a short-lived JWT for showcase access."""
    expires_in = SHOWCASE_TOKEN_EXPIRE_HOURS * 3600
    expire = datetime.now(timezone.utc) + timedelta(hours=SHOWCASE_TOKEN_EXPIRE_HOURS)
    payload = {
        "sub": access_id,
        "type": "showcase",
        "name": customer_name,
        "exp": expire,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, expires_in


async def require_showcase_auth(
    authorization: str | None = Header(None),
    access_token: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> EgoShowcaseAccess:
    """Validate showcase JWT from header or query param."""
    token: str | None = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:].strip()
    if not token and access_token:
        token = access_token.strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing showcase token",
        )

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired showcase token",
        )

    if payload.get("type") != "showcase":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not a showcase token",
        )

    access_id = payload.get("sub")
    if not access_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
        )

    access = await EgoShowcaseAccessRepo.get(db, access_id)
    if not access or not access.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access revoked",
        )

    if access.expires_at and access.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access expired",
        )

    return access


# ---------------------------------------------------------------------------
# Public endpoints (showcase auth)
# ---------------------------------------------------------------------------


@router.post("/auth", response_model=ShowcaseAuthResponse)
async def showcase_authenticate(
    body: ShowcaseAuthRequest,
    db: AsyncSession = Depends(get_db),
):
    """Validate an access code and return a showcase JWT."""
    code_hash = _hash_code(body.code)
    access = await EgoShowcaseAccessRepo.get_by_code_hash(db, code_hash)

    if not access or not access.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access code",
        )

    if access.expires_at and access.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access code expired",
        )

    await EgoShowcaseAccessRepo.touch_last_used(db, str(access.id))
    await db.commit()

    token, expires_in = _create_showcase_token(str(access.id), access.customer_name)
    return ShowcaseAuthResponse(
        token=token,
        customer_name=access.customer_name,
        expires_in=expires_in,
    )


# ---------------------------------------------------------------------------
# Catalog endpoints (showcase-auth protected)
# ---------------------------------------------------------------------------


@router.get("/catalog", response_model=ShowcaseCatalogResponse)
async def get_catalog(
    category: str | None = None,
    db: AsyncSession = Depends(get_db),
    _access: EgoShowcaseAccess = Depends(require_showcase_auth),
):
    """Return showcase-ready segments grouped by category.

    A segment is showcase-ready when it has at least an overlay_key or rrd_key
    (fully processed through the pipeline).  Overlay thumbnails are presigned
    inline so the frontend can render them without per-segment round-trips.
    """
    from core.infrastructure.r2 import R2Client, get_ego_r2_bucket_name

    query = (
        select(
            EgoSegment.id,
            EgoSegment.episode_id,
            EgoSegment.dataset_id,
            EgoDataset.name.label("dataset_name"),
            EgoDataset.s3_bucket.label("dataset_bucket"),
            EgoSegment.duration_s,
            EgoSegment.category,
            EgoSegment.subcategory,
            EgoSegment.hand_coverage,
            EgoSegment.mean_hand_confidence,
            EgoSegment.overlay_key,
            EgoSegment.rrd_key,
            EgoSegment.egodex_keys,
            EgoSegment.camera_info,
        )
        .join(EgoDataset, EgoSegment.dataset_id == EgoDataset.id)
        .where(EgoSegment.overlay_key.isnot(None))
    )

    if category:
        query = query.where(EgoSegment.category == category)

    query = query.order_by(
        EgoSegment.category,
        EgoSegment.subcategory,
        EgoSegment.hand_coverage.desc().nulls_last(),
    )

    result = await db.execute(query)
    rows = result.all()

    # Batch-presign overlay thumbnails (local HMAC signing, no network).
    # Overlays live in the output bucket (R2_OUTPUT_BUCKET), not the ego bucket.
    r2 = R2Client()
    overlay_bucket = settings.r2_ego_output_bucket_name or get_ego_r2_bucket_name()
    thumbnail_urls: dict[str, str] = {}
    for row in rows:
        if row.overlay_key:
            thumbnail_urls[row.id] = r2.proxy_url(
                row.overlay_key, bucket=overlay_bucket,
            )

    segments = []
    categories_set: set[str] = set()
    for row in rows:
        if row.category:
            categories_set.add(row.category)
        segments.append(
            ShowcaseSegmentResponse(
                id=row.id,
                episode_id=row.episode_id,
                dataset_id=row.dataset_id,
                dataset_name=row.dataset_name,
                duration_s=row.duration_s,
                category=row.category,
                subcategory=row.subcategory,
                hand_coverage=row.hand_coverage,
                mean_hand_confidence=row.mean_hand_confidence,
                has_overlay=row.overlay_key is not None,
                has_rrd=row.rrd_key is not None,
                has_egodex=bool(row.egodex_keys),
                camera_info=row.camera_info,
                thumbnail_url=thumbnail_urls.get(row.id),
            )
        )

    return ShowcaseCatalogResponse(
        segments=segments,
        total=len(segments),
        categories=sorted(categories_set),
    )


@router.get("/segments/{segment_id}/presign")
async def presign_showcase_asset(
    segment_id: str,
    asset: str = Query(..., description="Asset type: overlay, rrd, or egodex"),
    db: AsyncSession = Depends(get_db),
    _access: EgoShowcaseAccess = Depends(require_showcase_auth),
):
    """Generate a presigned R2 URL for a showcase segment asset."""
    from core.repository import EgoSegmentRepo
    from core.infrastructure.r2 import R2Client
    from services.ego.storage import get_ego_dataset_r2_bucket

    segment = await EgoSegmentRepo.get(db, segment_id)
    if not segment:
        raise HTTPException(status_code=404, detail="Segment not found")

    key_map = {
        "overlay": segment.overlay_key,
        "rrd": segment.rrd_key,
        "clean": segment.clean_key,
    }

    if asset == "egodex" and segment.egodex_keys:
        key = segment.egodex_keys[0] if segment.egodex_keys else None
    else:
        key = key_map.get(asset)

    if not key:
        raise HTTPException(status_code=404, detail=f"No {asset} asset available for this segment")

    # Overlays live in the output bucket; all other assets in the ego bucket.
    if asset == "overlay" and settings.r2_ego_output_bucket_name:
        bucket = settings.r2_ego_output_bucket_name
    else:
        bucket = await get_ego_dataset_r2_bucket(db, segment.dataset_id)
    r2 = R2Client()
    url = r2.proxy_url(key, bucket=bucket)
    return {"url": url, "key": key, "asset": asset}


# ---------------------------------------------------------------------------
# Teleop showcase endpoints (showcase-auth protected)
# ---------------------------------------------------------------------------


@router.get("/teleop/catalog", response_model=ShowcaseTeleopCatalog)
async def get_teleop_catalog(
    db: AsyncSession = Depends(get_db),
    _access: EgoShowcaseAccess = Depends(require_showcase_auth),
):
    """Return showcase-ready teleop datasets with task metadata."""
    from core.models import Task, TaskDataset

    query = (
        select(
            TaskDataset.id,
            Task.name.label("task_name"),
            Task.description.label("task_description"),
            TaskDataset.total_episodes,
            TaskDataset.total_frames,
            TaskDataset.total_duration_secs,
            TaskDataset.total_bytes,
            TaskDataset.created_at,
        )
        .join(Task, TaskDataset.task_id == Task.id)
        .where(
            TaskDataset.is_showcase.is_(True),
            TaskDataset.status == "ready",
        )
        .order_by(TaskDataset.created_at.desc())
    )

    result = await db.execute(query)
    rows = result.all()

    datasets = [
        ShowcaseTeleopDataset(
            id=row.id,
            task_name=row.task_name,
            task_description=row.task_description,
            total_episodes=row.total_episodes,
            total_frames=row.total_frames,
            total_duration_secs=row.total_duration_secs,
            total_bytes=row.total_bytes,
            created_at=row.created_at,
        )
        for row in rows
    ]

    return ShowcaseTeleopCatalog(datasets=datasets, total=len(datasets))


@router.get("/teleop/datasets/{dataset_id}", response_model=ShowcaseTeleopDatasetDetail)
async def get_teleop_dataset_detail(
    dataset_id: str,
    db: AsyncSession = Depends(get_db),
    _access: EgoShowcaseAccess = Depends(require_showcase_auth),
):
    """Return dataset detail with episode list and camera names."""
    from core.models import Episode, Task, TaskCollection, TaskDataset

    td = await db.execute(
        select(TaskDataset).where(
            TaskDataset.id == dataset_id,
            TaskDataset.is_showcase.is_(True),
            TaskDataset.status == "ready",
        )
    )
    dataset = td.scalar_one_or_none()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    task_result = await db.execute(select(Task).where(Task.id == dataset.task_id))
    task = task_result.scalar_one_or_none()

    dataset_resp = ShowcaseTeleopDataset(
        id=dataset.id,
        task_name=task.name if task else "Unknown",
        task_description=task.description if task else None,
        total_episodes=dataset.total_episodes,
        total_frames=dataset.total_frames,
        total_duration_secs=dataset.total_duration_secs,
        total_bytes=dataset.total_bytes,
        created_at=dataset.created_at,
    )

    # Get episodes from the dataset ledger (correct indices, no duplicates)
    from core.domains.dataset_episode.model import DatasetEpisode
    from core.infrastructure.config import get_r2_s3_config, settings
    from core.infrastructure.s3 import async_list_objects
    from core.infrastructure.s3_keys import parquet_key as make_parquet_key, video_dir_prefix as make_video_dir_prefix, video_key as make_video_key

    # Discover camera names from S3 (same pattern as QC camera-videos)
    camera_names: list[str] = []
    if dataset.s3_prefix:
        video_prefix = make_video_dir_prefix(dataset.s3_prefix, 0)
        bucket = dataset.s3_bucket or settings.r2_bucket_name
        try:
            objects = await async_list_objects(get_r2_s3_config(), bucket, video_prefix)
            cams: set[str] = set()
            for obj in objects:
                after = obj["Key"][len(video_prefix):]
                if "/" in after:
                    cams.add(after.split("/")[0])
            camera_names = sorted(cams)
        except Exception:
            logger.warning("Failed to discover cameras for dataset %s", dataset_id)

    # Build episode list with constructed video paths
    # Batch-presign first-camera thumbnails (local HMAC signing, no network).
    from core.infrastructure.r2 import R2Client
    r2 = R2Client()
    bucket = dataset.s3_bucket or settings.r2_bucket_name
    first_cam = camera_names[0] if camera_names else None

    episodes = []
    ledger_result = await db.execute(
        select(DatasetEpisode, Episode)
        .join(Episode, DatasetEpisode.episode_id == Episode.id)
        .where(DatasetEpisode.dataset_id == dataset.id)
        .order_by(DatasetEpisode.dataset_index.asc())
    )
    for de, ep in ledger_result.all():
        # Construct video_paths from dataset prefix + camera names + dataset_index
        vp: dict[str, str] = {}
        thumb_url: str | None = None
        if dataset.s3_prefix and camera_names:
            for cam in camera_names:
                vp[cam] = make_video_key(dataset.s3_prefix, de.dataset_index, cam)
            if first_cam:
                thumb_url = r2.proxy_url(vp[first_cam], bucket=bucket)
        episodes.append(
            ShowcaseTeleopEpisode(
                id=ep.id,
                episode_index=de.dataset_index,
                frame_count=de.frame_count,
                duration_secs=de.duration_secs,
                video_paths=vp if vp else None,
                camera_config=ep.camera_config,
                thumbnail_url=thumb_url,
            )
        )

    return ShowcaseTeleopDatasetDetail(
        dataset=dataset_resp,
        episodes=episodes,
        camera_names=camera_names,
        robot_config=task.robot_config if task else None,
    )


@router.get("/teleop/datasets/{dataset_id}/files")
async def get_teleop_dataset_files(
    dataset_id: str,
    db: AsyncSession = Depends(get_db),
    _access: EgoShowcaseAccess = Depends(require_showcase_auth),
):
    """List all R2 keys under a showcase dataset's s3_prefix."""
    from core.infrastructure.r2 import R2Client
    from core.models import TaskDataset

    td = await db.execute(
        select(TaskDataset).where(
            TaskDataset.id == dataset_id,
            TaskDataset.is_showcase.is_(True),
            TaskDataset.status == "ready",
        )
    )
    dataset = td.scalar_one_or_none()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    if not dataset.s3_prefix:
        return {"keys": [], "prefix": None}

    r2 = R2Client()
    keys = await r2.list_object_keys(prefix=dataset.s3_prefix, bucket=dataset.s3_bucket)
    return {"keys": keys, "prefix": dataset.s3_prefix}


@router.get("/teleop/presign-file")
async def presign_teleop_file(
    dataset_id: str,
    key: str,
    db: AsyncSession = Depends(get_db),
    _access: EgoShowcaseAccess = Depends(require_showcase_auth),
):
    """Presign any key within a showcase dataset's s3_prefix (security boundary)."""
    from core.infrastructure.r2 import R2Client
    from core.models import TaskDataset

    td = await db.execute(
        select(TaskDataset).where(
            TaskDataset.id == dataset_id,
            TaskDataset.is_showcase.is_(True),
            TaskDataset.status == "ready",
        )
    )
    dataset = td.scalar_one_or_none()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    if not dataset.s3_prefix or not key.startswith(dataset.s3_prefix):
        raise HTTPException(status_code=400, detail="Key is not within dataset prefix")

    r2 = R2Client()
    url = r2.proxy_url(key, bucket=dataset.s3_bucket)
    return {"url": url, "key": key}


# ---------------------------------------------------------------------------
# Teleop parquet data (showcase-auth protected)
# ---------------------------------------------------------------------------

PARQUET_CACHE_DIR = Path("/tmp/showcase_parquet_cache")
PARQUET_CACHE_TTL = 3600


@router.get("/teleop/datasets/{dataset_id}/episodes/{episode_id}/parquet-data")
async def get_teleop_episode_parquet_data(
    dataset_id: str,
    episode_id: str,
    columns: str | None = Query(None, description="Comma-separated column names"),
    offset: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=5000),
    downsample: int = Query(1, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _access: EgoShowcaseAccess = Depends(require_showcase_auth),
):
    """Read parquet data for a showcase teleop episode and return as JSON."""
    from core.domains.dataset_episode.model import DatasetEpisode
    from core.infrastructure.r2 import R2Client
    from core.infrastructure.s3_keys import parquet_key as make_parquet_key
    from core.models import Episode, TaskDataset

    td = await db.execute(
        select(TaskDataset).where(
            TaskDataset.id == dataset_id,
            TaskDataset.is_showcase.is_(True),
            TaskDataset.status == "ready",
        )
    )
    dataset = td.scalar_one_or_none()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    if not dataset.s3_prefix:
        raise HTTPException(status_code=404, detail="Dataset has no S3 prefix")

    # Look up the episode's dataset_index via the ledger
    ledger_result = await db.execute(
        select(DatasetEpisode)
        .where(
            DatasetEpisode.dataset_id == dataset_id,
            DatasetEpisode.episode_id == episode_id,
        )
    )
    de = ledger_result.scalar_one_or_none()
    if not de:
        raise HTTPException(status_code=404, detail="Episode not in dataset")

    pq_key = make_parquet_key(dataset.s3_prefix, de.dataset_index)

    # Download with caching
    cache_path = PARQUET_CACHE_DIR / f"{dataset_id}_{episode_id}.parquet"
    cache_valid = cache_path.exists() and (time.time() - cache_path.stat().st_mtime) < PARQUET_CACHE_TTL

    if not cache_valid:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            r2 = R2Client()
            bucket = dataset.s3_bucket or settings.r2_bucket_name
            await r2.download_file(pq_key, cache_path, bucket=bucket)
        except Exception:
            logger.exception("Failed to download parquet for showcase episode %s/%s", dataset_id, episode_id)
            raise HTTPException(status_code=502, detail="Failed to download parquet from storage")

    # Read with pyarrow
    def _read_parquet():
        table = pq.read_table(str(cache_path))
        schema = table.schema
        total_frames = table.num_rows
        all_column_names = [field.name for field in schema]

        numeric_columns = []
        for field in schema:
            type_str = str(field.type)
            if "binary" in type_str or "large_binary" in type_str:
                continue
            if field.name.startswith("observation.images."):
                continue
            if "list" in type_str or "float" in type_str or "int" in type_str or "double" in type_str:
                numeric_columns.append(field.name)

        requested = None
        if columns:
            requested = [c.strip() for c in columns.split(",")]
            data_columns = [c for c in requested if c in numeric_columns]
        else:
            data_columns = numeric_columns

        end = min(offset + limit * downsample, total_frames)
        indices = list(range(offset, end, downsample))

        fps = 30.0
        if "timestamp" in all_column_names and total_frames >= 2:
            t0 = table.column("timestamp")[0].as_py()
            t1 = table.column("timestamp")[1].as_py()
            if t0 is not None and t1 is not None:
                dt = t1 - t0
                if dt > 0:
                    fps = round(1.0 / dt, 1)

        result_columns = {}
        for col_name in data_columns:
            if col_name not in all_column_names:
                continue
            col = table.column(col_name)
            field = schema.field(col_name)
            type_str = str(field.type)

            if "list" in type_str:
                raw_data = [col[i].as_py() for i in indices]
                dims = len(raw_data[0]) if raw_data else 0
                result_columns[col_name] = {"type": type_str, "dimensions": dims, "data": raw_data}
            else:
                raw_data = [col[i].as_py() for i in indices]
                result_columns[col_name] = {"type": type_str, "dimensions": 1, "data": raw_data}

        return {
            "episode_id": episode_id,
            "total_frames": total_frames,
            "fps": fps,
            "returned_frames": len(indices),
            "offset": offset,
            "columns": result_columns,
            "column_names": all_column_names,
            "numeric_columns": numeric_columns,
        }

    try:
        result = await asyncio.to_thread(_read_parquet)
    except Exception:
        logger.exception("Failed to read parquet for showcase episode %s/%s", dataset_id, episode_id)
        raise HTTPException(status_code=500, detail="Failed to read parquet data")

    return result


# ---------------------------------------------------------------------------
# Admin endpoints (manager/admin auth)
# ---------------------------------------------------------------------------


@router.get("/access-codes", response_model=list[ShowcaseAccessResponse])
async def list_access_codes(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """List showcase access codes (admin only)."""
    if include_inactive:
        records = await EgoShowcaseAccessRepo.list_all(db)
    else:
        records = await EgoShowcaseAccessRepo.list_active(db)
    return records


@router.post("/access-codes", response_model=ShowcaseAccessCreated, status_code=201)
async def create_access_code(
    body: ShowcaseAccessCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Create a showcase access code (admin only).

    If ``body.code`` is provided, uses that as the code; otherwise generates
    a random 24-char URL-safe token.  Returns the plaintext code exactly once.
    """
    code = body.code.strip() if body.code else secrets.token_urlsafe(18)
    if len(code) < 6:
        raise HTTPException(status_code=400, detail="Code must be at least 6 characters")
    code_hash = _hash_code(code)

    access = await EgoShowcaseAccessRepo.create(
        db,
        customer_name=body.customer_name,
        code_hash=code_hash,
        code_prefix=code[:8],
        code_plaintext=code,
        expires_at=body.expires_at,
        notes=body.notes,
    )
    await db.commit()

    return ShowcaseAccessCreated(
        id=access.id,
        customer_name=access.customer_name,
        code_prefix=access.code_prefix,
        is_active=access.is_active,
        expires_at=access.expires_at,
        last_used_at=access.last_used_at,
        notes=access.notes,
        created_at=access.created_at,
        updated_at=access.updated_at,
        code=code,
    )


@router.patch("/access-codes/{access_id}", response_model=ShowcaseAccessResponse)
async def update_access_code(
    access_id: str,
    is_active: bool | None = None,
    notes: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Activate/deactivate a showcase access code (admin only)."""
    updates = {}
    if is_active is not None:
        updates["is_active"] = is_active
    if notes is not None:
        updates["notes"] = notes

    if not updates:
        raise HTTPException(status_code=400, detail="No updates provided")

    access = await EgoShowcaseAccessRepo.update(db, access_id, **updates)
    if not access:
        raise HTTPException(status_code=404, detail="Access code not found")
    await db.commit()
    return access


@router.delete("/access-codes/{access_id}", status_code=204)
async def delete_access_code(
    access_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Delete a showcase access code (admin only)."""
    deleted = await EgoShowcaseAccessRepo.delete(db, access_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Access code not found")
    await db.commit()


# ---------------------------------------------------------------------------
# Admin management endpoints (manager/admin auth)
# ---------------------------------------------------------------------------


@router.get("/admin/teleop-datasets", response_model=list[AdminTeleopDatasetItem])
async def list_teleop_datasets_for_showcase(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """List all ready teleop datasets with their showcase status."""
    from core.models import Task, TaskDataset

    query = (
        select(
            TaskDataset.id,
            TaskDataset.task_id,
            Task.name.label("task_name"),
            TaskDataset.total_episodes,
            TaskDataset.total_frames,
            TaskDataset.total_duration_secs,
            TaskDataset.total_bytes,
            TaskDataset.is_showcase,
            TaskDataset.created_at,
            TaskDataset.completed_at,
        )
        .join(Task, TaskDataset.task_id == Task.id)
        .where(TaskDataset.status == "ready")
        .order_by(TaskDataset.created_at.desc())
    )

    result = await db.execute(query)
    return [
        AdminTeleopDatasetItem(
            id=row.id,
            task_id=row.task_id,
            task_name=row.task_name,
            total_episodes=row.total_episodes,
            total_frames=row.total_frames,
            total_duration_secs=row.total_duration_secs,
            total_bytes=row.total_bytes,
            is_showcase=row.is_showcase,
            created_at=row.created_at,
            completed_at=row.completed_at,
        )
        for row in result.all()
    ]


@router.get("/admin/ego-summary", response_model=AdminEgoCatalogSummary)
async def get_ego_catalog_summary(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Aggregate showcase-ready ego segments grouped by category."""
    from sqlalchemy import case, func

    category_label = func.coalesce(EgoSegment.category, "uncategorized").label("name")
    query = (
        select(
            category_label,
            func.count().label("segment_count"),
            func.coalesce(func.sum(EgoSegment.duration_s), 0).label("total_duration_s"),
            func.sum(case((EgoSegment.overlay_key.isnot(None), 1), else_=0)).label("has_overlay"),
            func.sum(case((EgoSegment.rrd_key.isnot(None), 1), else_=0)).label("has_rrd"),
        )
        .where(EgoSegment.overlay_key.isnot(None))
        .group_by(category_label)
        .order_by(func.count().desc())
    )

    result = await db.execute(query)
    rows = result.all()

    categories = [
        AdminEgoCategoryItem(
            name=row.name,
            segment_count=row.segment_count,
            total_duration_s=float(row.total_duration_s),
            has_overlay=row.has_overlay,
            has_rrd=row.has_rrd,
        )
        for row in rows
    ]

    total = sum(c.segment_count for c in categories)
    return AdminEgoCatalogSummary(total_segments=total, categories=categories)
