"""Dataset ingestion endpoints.

POST /ingest stages the file, creates a pending job, and enqueues it for async
processing.  The user polls GET /ingestions/{id} to track progress.
"""

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user
from core.models import User
from core.repository import IngestionJobRepo
from core.domains.ingestion.schema import IngestionDownloadResponse, IngestionResponse
from services.ingestion.workflows import create_ingestion_job, get_download_url
from services.ingestion.queue import enqueue_ingestion

router = APIRouter(tags=["ingestion"])


@router.post("/ingest", response_model=IngestionResponse)
async def ingest_dataset(
    file: UploadFile = File(...),
    target_format: str = Query("robodm"),
    convert: bool = Query(True, description="Convert to target_format. If false, upload source as-is."),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    job = await create_ingestion_job(
        db, user_id=user.id, file=file, target_format=target_format, convert=convert,
    )
    if job.status != "failed":
        try:
            await enqueue_ingestion(str(job.id))
        except Exception:
            import logging
            logging.getLogger(__name__).warning(
                "Could not enqueue ingestion job %s (Redis unavailable?)", job.id,
            )
    return job


@router.get("/ingestions", response_model=list[IngestionResponse])
async def list_ingestions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    jobs, _total = await IngestionJobRepo.list_paginated(db, user_id=user.id, page=page, page_size=page_size)
    return jobs


@router.get("/ingestions/{job_id}", response_model=IngestionResponse)
async def get_ingestion(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    job = await IngestionJobRepo.get(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Ingestion job not found")
    return job


@router.get("/ingestions/{job_id}/download", response_model=IngestionDownloadResponse)
async def download_ingestion(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    job = await IngestionJobRepo.get(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Ingestion job not found")
    if job.status != "completed":
        raise HTTPException(status_code=400, detail="Ingestion job is not completed")

    url = await get_download_url(job)
    if not url:
        raise HTTPException(status_code=404, detail="Download not available")

    filename = job.source_filename
    if not filename.endswith(".vla"):
        filename = filename.rsplit(".", 1)[0] + ".vla"

    return IngestionDownloadResponse(
        download_url=url,
        filename=filename,
        size_bytes=job.output_size_bytes,
    )


@router.post("/ingestions/{job_id}/retry")
async def retry_ingestion(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Re-enqueue a pending or failed ingestion job."""
    job = await IngestionJobRepo.get(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Ingestion job not found")
    if job.status not in ("pending", "failed"):
        raise HTTPException(
            status_code=409,
            detail=f"Job status is '{job.status}', retry only allowed from 'pending' or 'failed'",
        )

    try:
        await enqueue_ingestion(str(job.id))
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not enqueue job — Redis unavailable: {exc}",
        )

    return {"id": job.id, "status": "enqueued"}


@router.delete("/ingestions/{job_id}")
async def delete_ingestion(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    job = await IngestionJobRepo.get(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Ingestion job not found")

    r2 = _get_r2()
    if job.output_key:
        await r2.delete_prefix(job.output_key, bucket=job.output_bucket)
    if job.staging_key:
        from core.infrastructure.config import settings
        await r2.delete_object(job.staging_key, bucket=settings.r2_bucket_name)

    await db.delete(job)
    await db.commit()
    return {"deleted": True}


def _get_r2():
    from core.infrastructure.r2 import R2Client
    return R2Client()
