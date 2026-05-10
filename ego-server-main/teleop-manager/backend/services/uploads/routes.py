"""Uploads service routes: dataset uploads CRUD with state machine enforcement and S3 presigning."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import (
    resolve_s3_for_upload,
    resolve_s3_presign_for_upload,
)
from core.infrastructure.s3 import async_list_objects, async_presign_url
from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.upload.schema import UploadCreate, UploadUpdate, UploadResponse, UploadSummary
from services.uploads.workflows import retry_upload, update_upload_with_cascade
from core.repository import DatasetUploadRepo

logger = logging.getLogger(__name__)

router = APIRouter(tags=["dataset-uploads"])


@router.post("", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def create_upload(
    body: UploadCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    # Idempotency: return existing upload if idempotency_key matches
    if body.idempotency_key:
        from sqlalchemy import select
        from core.domains.upload.model import DatasetUpload

        existing = await db.execute(
            select(DatasetUpload).where(
                DatasetUpload.idempotency_key == body.idempotency_key
            )
        )
        existing_upload = existing.scalar_one_or_none()
        if existing_upload:
            return existing_upload

    upload = await DatasetUploadRepo.create(db, **body.model_dump())
    await db.commit()
    await db.refresh(upload)
    return upload


@router.get("", response_model=list[UploadResponse])
async def list_uploads(
    station_id: str | None = None,
    status_filter: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    filters = {}
    if station_id:
        filters["station_id"] = station_id
    if status_filter:
        filters["status"] = status_filter
    return await DatasetUploadRepo.list(db, **filters)


@router.get("/summary", response_model=UploadSummary)
async def upload_summary(
    station_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    counts = await DatasetUploadRepo.get_summary_counts(db, station_id=station_id)
    return UploadSummary(counts=counts)


@router.get("/station-stats")
async def upload_station_stats(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Per-station breakdown: episodes recorded, upload status counts, awaiting upload."""
    from sqlalchemy import case as sa_case, text
    from core.models import Episode, Station
    from core.domains.upload.model import DatasetUpload

    rows = (await db.execute(text("""
        SELECT
            s.id AS station_id,
            s.name AS station_name,
            s.is_archived,
            count(DISTINCT e.id) AS total_episodes,
            count(DISTINCT e.id) FILTER (WHERE e.status = 'completed') AS completed_episodes,
            count(DISTINCT e.id) FILTER (WHERE e.status = 'discarded') AS discarded_episodes,
            count(DISTINCT du.id) FILTER (WHERE du.status = 'pending') AS uploads_pending,
            count(DISTINCT du.id) FILTER (WHERE du.status = 'uploading') AS uploads_uploading,
            count(DISTINCT du.id) FILTER (WHERE du.status IN ('completed', 'verified')) AS uploads_completed,
            count(DISTINCT du.id) FILTER (WHERE du.status = 'failed') AS uploads_failed,
            count(DISTINCT e.id) FILTER (WHERE e.status = 'completed' AND du.id IS NULL) AS awaiting_upload
        FROM stations s
        LEFT JOIN episodes e ON e.station_id = s.id
        LEFT JOIN dataset_uploads du ON du.episode_id = e.id
        WHERE s.is_archived = false
        GROUP BY s.id, s.name, s.is_archived
        ORDER BY s.name
    """))).all()

    return [
        {
            "station_id": r.station_id,
            "station_name": r.station_name,
            "is_archived": r.is_archived,
            "total_episodes": r.total_episodes,
            "completed_episodes": r.completed_episodes,
            "discarded_episodes": r.discarded_episodes,
            "uploads_pending": r.uploads_pending,
            "uploads_uploading": r.uploads_uploading,
            "uploads_completed": r.uploads_completed,
            "uploads_failed": r.uploads_failed,
            "awaiting_upload": r.awaiting_upload,
        }
        for r in rows
    ]


@router.get("/{upload_id}", response_model=UploadResponse)
async def get_upload(
    upload_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    upload = await DatasetUploadRepo.get(db, upload_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found")
    return upload


@router.patch("/{upload_id}", response_model=UploadResponse)
async def update_upload(
    upload_id: str,
    body: UploadUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    upload = await DatasetUploadRepo.get(db, upload_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found")

    updates = body.model_dump(exclude_unset=True)

    try:
        await update_upload_with_cascade(db, upload, updates)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    await db.commit()
    await db.refresh(upload)
    return upload


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_upload(
    upload_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin", "manager")),
):
    """Delete a failed upload record. Only failed uploads can be deleted."""
    upload = await DatasetUploadRepo.get(db, upload_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found")

    if upload.status != "failed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only failed uploads can be deleted. Current status: {upload.status}",
        )

    await db.delete(upload)
    await db.commit()


@router.post("/{upload_id}/retry", response_model=UploadResponse)
async def retry_upload_endpoint(
    upload_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Retry a failed upload. Resets status to pending, clears error, increments attempt count."""
    upload = await DatasetUploadRepo.get(db, upload_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found")

    try:
        await retry_upload(db, upload)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    await db.commit()
    await db.refresh(upload)
    return upload


@router.get("/{upload_id}/presign")
async def presign_download(
    upload_id: str,
    path: str = Query(..., description="Object key relative to the upload's S3 prefix"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Generate a presigned GET URL for a file within an upload."""
    upload = await DatasetUploadRepo.get(db, upload_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found")

    if not upload.s3_prefix:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Upload has no S3 prefix (not yet uploaded)",
        )

    # Prevent path traversal and invalid characters
    import re

    if not path or not re.match(r'^[a-zA-Z0-9._/\-]+$', path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid path characters",
        )
    if ".." in path or path.startswith("/") or path.startswith("./"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path traversal not allowed",
        )

    object_key = f"{upload.s3_prefix}/{path}"

    presign_cfg, bucket = await resolve_s3_presign_for_upload(db, upload)
    url = await async_presign_url(presign_cfg, bucket, object_key, expires_in=3600)
    return {"url": url, "key": object_key, "expires_in": 3600}


@router.get("/{upload_id}/files")
async def list_upload_files(
    upload_id: str,
    prefix: str = Query("", description="Sub-prefix within the upload to list"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List files within an upload's S3 prefix."""
    upload = await DatasetUploadRepo.get(db, upload_id)
    if upload is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload not found")

    if not upload.s3_prefix:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Upload has no S3 prefix (not yet uploaded)",
        )

    full_prefix = f"{upload.s3_prefix}/{prefix}" if prefix else upload.s3_prefix

    internal_cfg, bucket = await resolve_s3_for_upload(db, upload)
    try:
        objects = await async_list_objects(internal_cfg, bucket, full_prefix)
        files = []
        for obj in objects:
            rel_key = obj["Key"][len(upload.s3_prefix) + 1:] if obj["Key"].startswith(upload.s3_prefix) else obj["Key"]
            files.append({
                "key": rel_key,
                "size": obj["Size"],
                "last_modified": obj["LastModified"].isoformat(),
            })
        return {"files": files, "count": len(files)}
    except Exception:
        logger.exception("Failed to list files for upload %s", upload_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to list files from storage",
        )
