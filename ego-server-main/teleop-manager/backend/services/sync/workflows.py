"""Sync batch operation handlers for offline station data synchronization.

Extracted from api/routers/sync.py inline logic.
All functions accept AsyncSession as first parameter.
"""
import logging
import uuid
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.episode.lifecycle import (
    cascade_episode_discard,
    ensure_qc_result,
    sync_completed_count,
)
from core.rules.state_machines import EPISODE_TRANSITIONS, validate_transition
from core.repository import CollectionRepo, DatasetUploadRepo, EpisodeRepo

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Individual operation handlers
# ---------------------------------------------------------------------------


async def _handle_create_episode(
    db: AsyncSession, payload: dict, station_id: str,
) -> str:
    """Create an episode. Returns 'applied' or 'skipped'."""
    collection_id = payload.get("collection_id")
    episode_index = payload.get("episode_index", 0)

    # Block episode creation for archived collections
    if collection_id:
        coll = await CollectionRepo.get(db, collection_id)
        if coll and coll.is_archived:
            raise ValueError("Cannot create episodes in an archived collection")

    # Check natural key for idempotency
    existing = await EpisodeRepo.find_by_natural_key(db, collection_id, episode_index, station_id)
    if existing is not None:
        return "skipped"

    nested = await db.begin_nested()
    try:
        episode = await EpisodeRepo.create(
            db,
            id=payload.get("id", str(uuid.uuid4())),
            collection_id=collection_id,
            station_id=station_id,
            operator_id=payload.get("operator_id"),
            episode_index=episode_index,
            status=payload.get("status", "recording"),
            frame_count=payload.get("frame_count", 0),
            duration_secs=payload.get("duration_secs", 0.0),
            task_description=payload.get("task_description"),
            dataset_path=payload.get("dataset_path"),
            session_id=payload.get("session_id"),
            camera_config=payload.get("camera_config"),
        )
    except IntegrityError:
        await nested.rollback()
        return "skipped"

    await ensure_qc_result(db, episode)
    if episode.status == "completed":
        await sync_completed_count(db, episode.collection_id)
    return "applied"


async def _handle_update_episode(
    db: AsyncSession, payload: dict,
) -> str:
    """Update an episode. Returns 'applied', 'skipped', or raises with error message."""
    episode_id = payload.get("episode_id")
    if not episode_id:
        raise ValueError("update_episode requires episode_id in payload")

    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise ValueError(f"Episode {episode_id} not found")

    updatable_fields = {
        "frame_count", "duration_secs", "status", "task_description",
        "dataset_path", "parquet_path", "video_paths",
    }

    new_status = payload.get("status")
    status_changed = new_status is not None and new_status != episode.status
    if status_changed:
        validate_transition(episode.status, new_status, EPISODE_TRANSITIONS)

    updated = False
    for field, value in payload.items():
        if field in updatable_fields and value is not None:
            setattr(episode, field, value)
            updated = True

    if updated:
        await db.flush()
        if status_changed:
            if episode.status == "discarded":
                await cascade_episode_discard(db, episode)
            else:
                await ensure_qc_result(db, episode)
                await sync_completed_count(db, episode.collection_id)
        return "applied"
    return "skipped"


def _parse_datetime_safe(value: str | None) -> datetime | None:
    """Parse an RFC3339/ISO8601 datetime string, returning None on failure."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


# Terminal success states that must not be overwritten by stale offline updates.
_UPLOAD_TERMINAL_STATES = frozenset({"completed", "verified"})

# Datetime fields that need string → datetime conversion from JSON payloads.
_UPLOAD_DATETIME_FIELDS = frozenset({"completed_at", "started_at"})


async def _handle_update_upload(
    db: AsyncSession, payload: dict,
) -> str:
    """Update a dataset upload status. Returns 'applied' or 'skipped'."""
    upload_id = payload.get("upload_id")
    if not upload_id:
        raise ValueError("update_upload requires upload_id")

    upload = await DatasetUploadRepo.get(db, upload_id)
    if upload is None:
        raise ValueError(f"Upload {upload_id} not found")

    updatable_fields = (
        "status", "completed_at", "started_at", "total_bytes",
        "transferred_bytes", "transfer_speed_bps", "error_message",
        "attempt_count",
    )

    # Guard: never regress from terminal success states.  A stale queued
    # "failed" or "uploading" must not overwrite a "completed" upload.
    new_status = payload.get("status")
    if (
        new_status
        and upload.status in _UPLOAD_TERMINAL_STATES
        and new_status not in _UPLOAD_TERMINAL_STATES
    ):
        logger.info(
            "Skipping stale update_upload %s: %s → %s blocked",
            upload_id, upload.status, new_status,
        )
        return "skipped"

    updated = False
    for field in updatable_fields:
        if field in payload and payload[field] is not None:
            value = payload[field]
            # Convert datetime strings to proper datetime objects for asyncpg
            if field in _UPLOAD_DATETIME_FIELDS and isinstance(value, str):
                value = _parse_datetime_safe(value)
                if value is None:
                    continue
            setattr(upload, field, value)
            updated = True

    if not updated:
        return "skipped"

    await db.flush()

    # Trigger QC cascade if upload is now completed
    if upload.status in ("completed", "verified"):
        episode = await EpisodeRepo.get(db, upload.episode_id)
        if episode:
            await ensure_qc_result(db, episode)

    return "applied"


async def _handle_create_upload(
    db: AsyncSession, payload: dict, station_id: str, idempotency_key: str,
) -> str:
    """Create a dataset upload. Returns 'applied' or 'skipped'."""
    nested = await db.begin_nested()
    try:
        upload = await DatasetUploadRepo.create(
            db,
            id=payload.get("id", str(uuid.uuid4())),
            episode_id=payload["episode_id"],
            station_id=station_id,
            local_directory=payload.get("local_directory"),
            s3_bucket=payload.get("s3_bucket"),
            s3_prefix=payload.get("s3_prefix"),
            total_bytes=payload.get("total_bytes"),
            manifest=payload.get("manifest"),
            status=payload.get("status", "pending"),
            cloud_sync_status=payload.get("cloud_sync_status", "direct"),
            idempotency_key=idempotency_key,
        )
    except IntegrityError:
        await nested.rollback()
        return "skipped"

    # If the upload is already completed, trigger QC for the episode
    if upload.status in ("completed", "verified"):
        episode = await EpisodeRepo.get(db, upload.episode_id)
        if episode:
            await ensure_qc_result(db, episode)

    return "applied"


# ---------------------------------------------------------------------------
# Batch processor
# ---------------------------------------------------------------------------


async def process_sync_batch(
    db: AsyncSession,
    station_id: str,
    operations: list[dict],
) -> dict:
    """Process a batch of sync operations.

    Each operation dict must have: op, idempotency_key, payload.

    Returns dict with applied, skipped, errors counts/details.
    """
    applied = 0
    skipped = 0
    errors: list[dict] = []

    for idx, op in enumerate(operations):
        op_type = op.get("op")
        idempotency_key = op.get("idempotency_key", "")
        payload = op.get("payload", {})

        try:
            async with db.begin_nested():
                if op_type == "create_episode":
                    result = await _handle_create_episode(db, payload, station_id)
                elif op_type == "update_episode":
                    result = await _handle_update_episode(db, payload)
                elif op_type == "create_upload":
                    result = await _handle_create_upload(
                        db, payload, station_id, idempotency_key,
                    )
                elif op_type == "update_upload":
                    result = await _handle_update_upload(db, payload)
                else:
                    errors.append({
                        "index": idx,
                        "op": op_type,
                        "idempotency_key": idempotency_key,
                        "error": f"Unknown operation type: {op_type}",
                    })
                    continue

            if result == "applied":
                applied += 1
            elif result == "skipped":
                skipped += 1
        except Exception as e:
            logger.warning("Sync op %d (%s) failed: %s", idx, op_type, e)
            errors.append({
                "index": idx,
                "op": op_type,
                "idempotency_key": idempotency_key,
                "error": str(e),
            })

    return {"applied": applied, "skipped": skipped, "errors": errors}
