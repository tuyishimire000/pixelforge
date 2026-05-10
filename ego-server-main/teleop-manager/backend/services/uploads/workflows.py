"""Upload update with QC cascade and retry.

Extracted from api/routers/uploads.py inline logic.
All functions accept AsyncSession as first parameter.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.episode.lifecycle import ensure_qc_result
from core.rules.state_machines import UPLOAD_TRANSITIONS, validate_transition
from core.repository import EpisodeRepo


async def update_upload_with_cascade(
    db: AsyncSession,
    upload,
    updates: dict,
) -> object:
    """Apply updates to an upload with state machine enforcement and QC trigger.

    Validates status transitions. When upload transitions to completed/verified,
    triggers QC analysis for the associated episode.

    Caller is responsible for commit.

    Raises ValueError for invalid state transitions.
    """
    if "status" in updates:
        try:
            validate_transition(upload.status, updates["status"], UPLOAD_TRANSITIONS)
        except ValueError:
            raise

    # Auto-set started_at when transitioning pending -> uploading
    if updates.get("status") == "uploading" and upload.status == "pending":
        if "started_at" not in updates or updates["started_at"] is None:
            from datetime import datetime, timezone

            updates["started_at"] = datetime.now(timezone.utc)

    old_status = upload.status
    for field, value in updates.items():
        setattr(upload, field, value)

    # When upload transitions to completed/verified, trigger QC analysis
    if upload.status in ("completed", "verified") and old_status != upload.status:
        episode = await EpisodeRepo.get(db, upload.episode_id)
        if episode:
            await db.flush()
            await ensure_qc_result(db, episode)

    return upload


async def retry_upload(db: AsyncSession, upload) -> object:
    """Retry a failed upload by resetting status to pending.

    Raises ValueError if upload is not in failed status or transition is invalid.

    Caller is responsible for commit.
    """
    if upload.status != "failed":
        raise ValueError(f"Only failed uploads can be retried. Current status: {upload.status}")

    try:
        validate_transition(upload.status, "pending", UPLOAD_TRANSITIONS)
    except ValueError:
        raise

    from datetime import datetime, timezone

    upload.status = "pending"
    upload.error_message = None
    upload.attempt_count = (upload.attempt_count or 0) + 1
    upload.last_attempt_at = datetime.now(timezone.utc)

    return upload
