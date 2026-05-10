"""Video sync workflow: facility MinIO → Cloudflare R2.

Triggered after QC approval. Copies episode video + parquet to R2 so that
cloud-hosted workers (annotation ensemble) can access them at US-local
latency instead of pulling from Africa over Tailscale.

Sync status lifecycle:
    local_only → syncing → synced
                        ↘ failed → (retry) → syncing → ...

Only QC-approved episodes are synced. Failed/discarded episodes never
leave the facility.
"""

from __future__ import annotations

import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import boto3
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import (
    MINIO_BUCKET,
    get_s3_config,
    get_s3_config_for_facility,
    get_facility_for_upload,
    settings,
)
from core.infrastructure.r2 import R2Client
from core.models import DatasetUpload, Episode

logger = logging.getLogger(__name__)


async def sync_episode_to_r2(db: AsyncSession, episode_id: str) -> bool:
    """Copy episode video + parquet from facility MinIO to R2.

    Returns True on success, False on failure (with error logged to upload record).
    Idempotent: re-running on an already-synced episode is a no-op.
    """
    episode = await db.get(Episode, episode_id)
    if episode is None:
        logger.warning("sync_episode_to_r2: episode %s not found", episode_id)
        return False

    upload_row = await db.execute(
        select(DatasetUpload).where(
            DatasetUpload.episode_id == episode_id,
            DatasetUpload.status.in_(["completed", "verified"]),
        )
    )
    upload = upload_row.scalar_one_or_none()

    if upload is None or not upload.s3_prefix:
        logger.warning("sync_episode_to_r2: no completed upload for episode %s", episode_id)
        return False

    # Already synced
    if upload.cloud_sync_status == "synced":
        logger.info("sync_episode_to_r2: episode %s already synced", episode_id)
        return True

    # Mark as syncing
    upload.cloud_sync_status = "syncing"
    upload.cloud_sync_error = None
    await db.commit()

    facility = await get_facility_for_upload(db, upload)
    bucket = upload.s3_bucket or (facility.minio_bucket if facility else MINIO_BUCKET)
    s3_prefix = upload.s3_prefix

    # Collect all keys to sync: parquet + videos
    keys_to_sync: list[str] = []

    if episode.parquet_path:
        keys_to_sync.append(f"{s3_prefix}/{episode.parquet_path}")

    for _cam_name, rel_path in (episode.video_paths or {}).items():
        keys_to_sync.append(f"{s3_prefix}/{rel_path}")

    if not keys_to_sync:
        logger.warning("sync_episode_to_r2: episode %s has no files to sync", episode_id)
        upload.cloud_sync_status = "failed"
        upload.cloud_sync_error = "No files to sync"
        await db.commit()
        return False

    logger.info(
        "sync_episode_to_r2: syncing %d files for episode %s to R2",
        len(keys_to_sync), episode_id,
    )

    try:
        s3_cfg = get_s3_config_for_facility(facility) if facility else get_s3_config()
        s3 = boto3.client("s3", **s3_cfg)
        r2 = R2Client()

        for key in keys_to_sync:
            with tempfile.NamedTemporaryFile(delete=True) as tmp:
                tmp_path = Path(tmp.name)

                logger.info("sync_episode_to_r2: downloading s3://%s/%s", bucket, key)
                s3.download_file(bucket, key, str(tmp_path))

                # Store under episodes/ prefix in R2 for namespacing
                r2_key = f"episodes/{key}"
                logger.info("sync_episode_to_r2: uploading to r2://%s/%s", settings.r2_bucket_name, r2_key)
                await r2.upload_file(tmp_path, r2_key)

        upload.cloud_sync_status = "synced"
        upload.cloud_sync_error = None
        upload.cloud_synced_at = datetime.now(UTC)
        await db.commit()

        logger.info("sync_episode_to_r2: episode %s synced successfully", episode_id)
        return True

    except Exception as exc:
        logger.exception("sync_episode_to_r2: failed for episode %s", episode_id)
        upload.cloud_sync_status = "failed"
        upload.cloud_sync_error = str(exc)[:500]
        await db.commit()
        return False


def get_r2_s3_config() -> dict:
    """Return boto3 client kwargs for reading from R2.

    Used by the annotation pipeline when cloud_sync_status == 'synced'.
    """
    return {
        "endpoint_url": settings.r2_endpoint_url,
        "aws_access_key_id": settings.r2_access_key_id,
        "aws_secret_access_key": settings.r2_secret_access_key,
        "region_name": "auto",
    }
