"""Dataset ingestion orchestration.

Request-time function:
  - create_ingestion_job  — stages raw file in R2, creates DB record, returns immediately

Worker function:
  - run_ingestion — downloads staged file, detects, validates, converts, uploads
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.ingestion.dataset.converter import convert as do_convert
from core.domains.ingestion.dataset.detector import detect_format
from core.domains.ingestion.dataset.validator import validate_conversion, validate_lerobot
from core.domains.ingestion.model import IngestionJob
from core.infrastructure.config import settings
from core.infrastructure.r2 import R2Client

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Request-time: create job + stage raw file (fast — runs during POST)
# ---------------------------------------------------------------------------

async def create_ingestion_job(
    db: AsyncSession,
    user_id: str,
    file: UploadFile,
    target_format: str = "robodm",
    convert: bool = True,
) -> IngestionJob:
    """Stage the raw upload in R2 and create a pending job record.

    Returns the job immediately — the arq worker will pick it up.
    """
    job = IngestionJob(
        user_id=user_id,
        source_filename=file.filename or "unknown",
        target_format=target_format,
        conversion_requested=convert,
        status="pending",
        stage="staging",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    try:
        content = await file.read()
        job.source_size_bytes = len(content)

        staging_key = f"staging/{job.id}/{file.filename or 'upload'}"
        tmp = Path(tempfile.mktemp(suffix=file.filename or "upload"))
        try:
            await asyncio.to_thread(tmp.write_bytes, content)
            r2 = R2Client()
            await r2.upload_file(tmp, staging_key, bucket=settings.r2_bucket_name)
        finally:
            tmp.unlink(missing_ok=True)

        job.staging_key = staging_key
        await db.commit()
    except Exception as exc:
        job.status = "failed"
        job.error_message = f"Staging failed: {exc}"
        job.completed_at = datetime.now(UTC)
        await db.commit()

    await db.refresh(job)
    return job


# ---------------------------------------------------------------------------
# Worker: full ingestion pipeline (slow — runs in arq worker process)
# ---------------------------------------------------------------------------

async def _set_stage(db: AsyncSession, job: IngestionJob, stage: str) -> None:
    job.stage = stage
    await db.commit()


async def _fail(db: AsyncSession, job: IngestionJob, error_message: str) -> None:
    job.status = "failed"
    job.error_message = error_message
    job.completed_at = datetime.now(UTC)
    await db.commit()


async def run_ingestion(db: AsyncSession, job_id: str) -> None:
    """Full ingestion pipeline. Called by the arq worker, NOT by a request handler.

    Each stage commits progress to the DB so the user can poll for status.
    """
    job = await db.get(IngestionJob, job_id)
    if not job or job.status not in ("pending", "failed"):
        return

    job.status = "processing"
    await db.commit()

    r2 = R2Client()
    bucket = settings.r2_bucket_name
    tmp_dir: str | None = None

    try:
        # ── Step 1: Download staged file from R2 ──
        await _set_stage(db, job, "downloading")
        tmp_dir = tempfile.mkdtemp(prefix="ingest_")
        raw_file_path = Path(tmp_dir) / job.source_filename
        if not job.staging_key:
            await _fail(db, job, "No staging key — raw file was not staged")
            return
        await r2.download_file(job.staging_key, raw_file_path, bucket=bucket)

        # ── Step 2: Extract ──
        await _set_stage(db, job, "extracting")
        dataset_path = _unpack(raw_file_path, Path(tmp_dir))

        # ── Step 3: Detect format ──
        await _set_stage(db, job, "detecting")
        detection = detect_format(dataset_path)
        job.detected_format = detection.format
        job.episode_count = detection.episode_count
        job.robot_type = detection.robot_type
        job.cameras = detection.cameras
        job.fps = detection.fps
        await db.commit()

        if detection.format == "unknown":
            await _fail(db, job, "Could not detect dataset format")
            return

        # ── Step 4: Validate source ──
        await _set_stage(db, job, "validating_source")
        if detection.format.startswith("lerobot"):
            src_val = validate_lerobot(dataset_path)
            job.source_validation_passed = src_val.valid
            job.source_validation_checks = [c.to_dict() for c in src_val.checks]
            await db.commit()

            if not src_val.valid:
                failed_names = [c.name for c in src_val.failed]
                await _fail(db, job, f"Source validation failed: {', '.join(failed_names)}")
                return
        else:
            job.source_validation_passed = True
            await db.commit()

        key_prefix = f"ingestions/{job.id}"

        if job.conversion_requested:
            # ── Step 5: Convert ──
            await _set_stage(db, job, "converting")
            output_dir = Path(tmp_dir) / "converted"
            output_dir.mkdir()
            result = do_convert(
                dataset_path, output_dir,
                target_format=job.target_format,
                source_format=detection.format,
            )
            job.conversion_strategy = result.strategy
            await db.commit()

            if not result.success:
                await _fail(db, job, f"Conversion failed: {result.error}")
                return

            # ── Step 6: Validate conversion ──
            await _set_stage(db, job, "validating_output")
            conv_val = validate_conversion(dataset_path, output_dir)
            job.conversion_validation_passed = conv_val.valid
            job.conversion_validation_checks = [c.to_dict() for c in conv_val.checks]
            await db.commit()

            if not conv_val.valid:
                failed_names = [c.name for c in conv_val.failed]
                await _fail(db, job, f"Conversion validation failed: {', '.join(failed_names)}")
                return

            # ── Step 7: Upload source + converted to R2 ──
            await _set_stage(db, job, "uploading")
            source_bytes = await r2.upload_directory(
                dataset_path, f"{key_prefix}/source", bucket=bucket,
            )
            converted_bytes = await r2.upload_directory(
                output_dir, f"{key_prefix}/converted", bucket=bucket,
            )
            job.output_size_bytes = source_bytes + converted_bytes
            job.output_file_count = len(result.output_files)
        else:
            # No conversion — upload source as-is
            job.conversion_strategy = "none"
            await _set_stage(db, job, "uploading")
            source_bytes = await r2.upload_directory(
                dataset_path, f"{key_prefix}/source", bucket=bucket,
            )
            source_files = [f for f in dataset_path.rglob("*") if f.is_file()]
            job.output_size_bytes = source_bytes
            job.output_file_count = len(source_files)

        job.output_bucket = bucket
        job.output_key = key_prefix
        await db.commit()

        # ── Step 8: Clean up staging file from R2 ──
        await _set_stage(db, job, "cleaning_up")
        if job.staging_key:
            await r2.delete_object(job.staging_key, bucket=bucket)
            job.staging_key = None

        # ── Done ──
        job.status = "completed"
        job.stage = "done"
        job.completed_at = datetime.now(UTC)
        await db.commit()

    except Exception as exc:
        logger.exception("Unhandled error in ingestion %s at stage %s", job_id, job.stage)
        job.status = "failed"
        job.error_message = f"Unhandled error in stage '{job.stage}': {exc}"
        job.completed_at = datetime.now(UTC)
        await db.commit()
        raise  # let arq handle retry logic

    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _unpack(upload_path: Path, tmp_path: Path) -> Path:
    """Unzip/untar the upload if needed and return the dataset directory."""
    name = upload_path.name.lower()
    extract_dir = tmp_path / "extracted"

    if name.endswith(".zip"):
        with zipfile.ZipFile(upload_path) as zf:
            zf.extractall(extract_dir)
    elif name.endswith((".tar.gz", ".tgz")):
        shutil.unpack_archive(str(upload_path), str(extract_dir))
    else:
        return upload_path.parent

    children = [p for p in extract_dir.iterdir() if not p.name.startswith(".")]
    if len(children) == 1 and children[0].is_dir():
        return children[0]
    return extract_dir


# ---------------------------------------------------------------------------
# CRUD helper (used by routes for download URL generation)
# ---------------------------------------------------------------------------

async def get_download_url(job: IngestionJob) -> str | None:
    """Generate a presigned download URL for a completed job."""
    if job.status != "completed" or not job.output_key:
        return None
    r2 = R2Client()
    return await r2.presigned_get(job.output_key, bucket=job.output_bucket)
