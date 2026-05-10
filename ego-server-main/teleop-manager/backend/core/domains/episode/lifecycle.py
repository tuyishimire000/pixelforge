"""Episode lifecycle hooks: auto-create QC results with real analysis.

Cross-domain cascade logic for episodes, collections, and QC.
Unidirectional dependency: episode_lifecycle -> qc_analysis.
"""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone

import boto3
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import resolve_s3_for_upload
from core.domains.qc.analysis import (
    apply_zscore_flags,
    edge_stats_to_metrics,
    run_qc_analysis,
    try_load_edge_qc_stats,
)
from core.domains.episode.model import Episode
from core.repository import (
    CollectionRepo,
    DatasetUploadRepo,
    EpisodeRepo,
    QcAssignmentRepo,
    QcResultRepo,
)

logger = logging.getLogger(__name__)


def _read_dataset_fps(s3_client, bucket: str, s3_prefix: str) -> int | None:
    """Read target FPS from the dataset's meta/info.json in S3."""
    key = f"{s3_prefix}/meta/info.json"
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        info = json.loads(resp["Body"].read())
        fps = info.get("fps")
        if fps is not None:
            return int(fps)
    except Exception:
        logger.debug("Could not read dataset fps from %s/%s", bucket, key)
    return None


async def _get_task_zscore_stats(
    db: AsyncSession, task_id: str,
) -> dict[str, tuple[float, float, int]]:
    """Query existing QC results across all collections in a task and return
    (mean, std, count) for mean_jerk and mean_action_norm."""
    return await QcResultRepo.get_jerk_action_stats_for_task(db, task_id)


async def ensure_qc_result(db: AsyncSession, episode: Episode) -> None:
    """Create a QC result for a completed/discarded episode if one doesn't exist.

    For completed episodes: looks up DatasetUpload for S3 location, runs
    run_qc_analysis(), and creates QcResult with all computed metrics.

    For discarded episodes: creates "discarded" QC immediately (no analysis).

    Fail-safe: if analysis crashes, creates "flagged" QC with error in notes.

    Race-safe: handles concurrent calls via unique constraint on episode_id.
    """
    if episode.status not in ("completed", "discarded"):
        return

    # Check if QC result already exists
    if await QcResultRepo.exists_for_episode(db, episode.id):
        return

    # Prepare QC result kwargs based on episode status
    if episode.status == "discarded":
        # Discarded episodes get immediate discard status, no analysis
        qc_kwargs = dict(
            id=str(uuid.uuid4()),
            episode_id=episode.id,
            status="discarded",
            auto_checked_at=datetime.now(timezone.utc),
        )
    else:
        # Completed episodes: run real analysis
        try:
            # Find the upload record for S3 location
            upload = await DatasetUploadRepo.get_verified_for_episode(db, episode.id)

            if not upload or not upload.s3_prefix:
                # No completed upload yet — skip QC creation.  The upload
                # router will call ensure_qc_result again once the upload
                # transitions to "completed".
                logger.info(
                    "Skipping QC for episode %s: no completed upload yet", episode.id
                )
                return

            s3_cfg, bucket = await resolve_s3_for_upload(db, upload)
            s3_client = boto3.client("s3", **s3_cfg)
            # Try edge-computed QC stats first (station writes a per-episode
            # file to meta/qc_stats/episode_NNNNNN.json before upload).
            # Falls back to full server-side analysis if not found.
            def _run_analysis():
                edge_stats = try_load_edge_qc_stats(
                    s3_client, bucket, upload.s3_prefix, episode.episode_index,
                )
                if edge_stats is not None:
                    logger.info(
                        "Using edge-computed QC stats for episode %s (status=%s, %d flags)",
                        episode.id, edge_stats.status, len(edge_stats.flags),
                    )
                    m = edge_stats_to_metrics(edge_stats)
                    # Tag as edge-computed for traceability
                    existing_notes = m.notes or ""
                    m.notes = (
                        f"edge_computed; {existing_notes}".strip("; ")
                        if existing_notes else "edge_computed"
                    )
                    return m

                logger.info(
                    "No edge QC stats found for episode %s, running server-side analysis",
                    episode.id,
                )
                target_fps = _read_dataset_fps(s3_client, bucket, upload.s3_prefix)
                return run_qc_analysis(
                    s3_client=s3_client,
                    bucket=bucket,
                    s3_prefix=upload.s3_prefix,
                    episode_index=episode.episode_index,
                    frame_count=episode.frame_count,
                    duration_secs=episode.duration_secs,
                    target_fps=target_fps,
                )

            # Both paths are synchronous (boto3 S3 reads + numpy) — offload
            # to a thread so we don't block the asyncio event loop.
            metrics = await asyncio.to_thread(_run_analysis)

            # Apply z-score flags for mean_jerk & mean_action_norm
            # against all episodes across the task (not just this collection)
            # so that stats are consistent regardless of operator/collection.
            try:
                collection = await CollectionRepo.get(db, episode.collection_id)
                if collection:
                    task_stats = await _get_task_zscore_stats(db, collection.task_id)
                    has_enough_samples = task_stats and all(
                        count >= 5 for _, _, count in task_stats.values()
                    )
                    if has_enough_samples:
                        apply_zscore_flags(metrics, task_stats)
            except Exception:
                logger.warning(
                    "Z-score flagging failed for episode %s, proceeding without",
                    episode.id, exc_info=True,
                )
            metrics.finalize()

            qc_kwargs = dict(
                id=str(uuid.uuid4()),
                episode_id=episode.id,
                status=metrics.status,
                manifest_verified=metrics.manifest_verified,
                hz_variance=metrics.hz_variance,
                dropped_frames=metrics.dropped_frames,
                frozen_frame_count=metrics.frozen_frame_count,
                alignment_score=metrics.alignment_score,
                mean_jerk=metrics.mean_jerk,
                max_jerk=metrics.max_jerk,
                mean_action_norm=metrics.mean_action_norm,
                max_action_norm=metrics.max_action_norm,
                idle_frame_count=metrics.idle_frame_count,
                start_state=metrics.start_state,
                end_state=metrics.end_state,
                video_frame_aligned=metrics.video_frame_aligned,
                video_frame_count=metrics.video_frame_count,
                parquet_frame_count=metrics.parquet_frame_count,
                notes=metrics.notes,
                auto_checked_at=datetime.now(timezone.utc),
            )

        except Exception as exc:
            logger.exception("QC analysis failed for episode %s", episode.id)
            qc_kwargs = dict(
                id=str(uuid.uuid4()),
                episode_id=episode.id,
                status="flagged",
                notes=f"qc_error: analysis crashed: {str(exc)[:200]}",
                auto_checked_at=datetime.now(timezone.utc),
            )

    # Use a savepoint so IntegrityError (race condition) doesn't roll back
    # the caller's pending changes (episode status, collection transitions).
    try:
        async with db.begin_nested():
            qc = await QcResultRepo.create(db, **qc_kwargs)
        logger.info("Auto-created QC result for episode %s: %s", episode.id, qc.status)
    except IntegrityError:
        logger.info(
            "QC result already exists for episode %s (race condition handled)",
            episode.id,
        )


async def retroactive_zscore_pass(db: AsyncSession, collection_id: str) -> int:
    """Re-evaluate z-score flags for all episodes in the parent task.

    Called when a collection transitions to 'completed'. Recalculates z-scores
    using stats from ALL collections in the same task so that every episode is
    compared against the same baseline. Stale z-score flags are removed and
    new ones added as needed, ensuring consistency regardless of episode order.
    """
    import re

    collection = await CollectionRepo.get(db, collection_id)
    if not collection:
        return 0

    task_stats = await _get_task_zscore_stats(db, collection.task_id)
    if not task_stats or not all(count >= 5 for _, _, count in task_stats.values()):
        return 0

    from core.domains.qc.analysis import QcMetrics, ZSCORE_FLAG_THRESHOLD

    # Re-evaluate ALL episodes in the task, not just this collection
    rows = await QcResultRepo.list_with_episodes_for_task(
        db, collection.task_id, statuses=("needs_review", "flagged", "approved"),
    )

    # Pattern to match existing z-score flag text in notes
    zscore_pattern = re.compile(
        r"(?:;\s*)?(?:High mean jerk|High action magnitude): z=[^\;]*"
    )

    updated = 0
    for qc, _episode in rows:
        if qc.mean_jerk is None and qc.mean_action_norm is None:
            continue

        # Compute fresh z-score flags
        metrics = QcMetrics()
        metrics.mean_jerk = qc.mean_jerk
        metrics.mean_action_norm = qc.mean_action_norm
        apply_zscore_flags(metrics, task_stats)

        # Strip old z-score flags from notes
        old_notes = qc.notes or ""
        cleaned_notes = zscore_pattern.sub("", old_notes).strip("; ").strip()

        # Build new notes with fresh z-score flags (if any)
        if metrics.flags:
            new_flag_text = "; ".join(metrics.flags)
            new_notes = f"{cleaned_notes}; {new_flag_text}".strip("; ") if cleaned_notes else new_flag_text
        else:
            new_notes = cleaned_notes or None

        # Determine if anything changed
        old_notes_normalized = old_notes or None
        if new_notes != old_notes_normalized:
            qc.notes = new_notes
            # Update status: flag if new z-score flags exist, un-flag if removed
            if metrics.flags and qc.status == "needs_review":
                qc.status = "flagged"
            elif not metrics.flags and qc.status == "flagged":
                # Only un-flag if no other (non-zscore) flags remain in notes
                remaining = cleaned_notes or ""
                has_other_flags = any(
                    kw in remaining for kw in (
                        "Low alignment", "Frozen frames", "Dropped frames",
                        "Low sample rate", "Abnormal sample rate", "High idle",
                        "Duration anomaly", "Manifest:", "Parquet structure",
                        "Video-parquet mismatch", "qc_error",
                    )
                )
                if not has_other_flags:
                    qc.status = "needs_review"
            updated += 1

    if updated:
        logger.info(
            "Retroactive z-score pass updated %d episodes in task %s (via collection %s)",
            updated, collection.task_id, collection_id,
        )
    return updated


async def trigger_collection_qc(db: AsyncSession, collection_id: str) -> int:
    """Batch-trigger QC for completed episodes missing QC, then run z-score pass.

    Called when a collection transitions to "completed". Most episodes will
    already have per-episode QC from their upload completion — this catches
    any stragglers and applies z-score flags across the full collection.
    """
    episodes = await EpisodeRepo.list(db, collection_id=collection_id, status="completed")
    triggered = 0
    for episode in episodes:
        if not await QcResultRepo.exists_for_episode(db, episode.id):
            await ensure_qc_result(db, episode)
            triggered += 1

    zscore_updated = await retroactive_zscore_pass(db, collection_id)
    logger.info(
        "Collection QC: %d new, %d z-score updated in collection %s",
        triggered, zscore_updated, collection_id,
    )
    return triggered + zscore_updated


async def sync_completed_count(db: AsyncSession, collection_id: str) -> int:
    """Recount completed episodes and persist to collection.completed_episodes."""
    count = await EpisodeRepo.count_completed(db, collection_id)

    collection = await CollectionRepo.get(db, collection_id)
    if collection is not None:
        collection.completed_episodes = count

    return count


async def cascade_episode_discard(db: AsyncSession, episode: Episode) -> None:
    """Cascade cleanup when an episode is discarded.

    - If a QcResult exists -> set status to "discarded" and delete QcAssignment rows
    - If no QcResult exists -> create one with status "discarded" (race-safe)
    - Sync the collection's completed_episodes counter
    """
    from core.rules.state_machines import QC_TRANSITIONS, validate_transition

    qc = await QcResultRepo.get_by_episode(db, episode.id)

    if qc is not None:
        # Transition existing QC to discarded
        if qc.status != "discarded":
            validate_transition(qc.status, "discarded", QC_TRANSITIONS)
            qc.status = "discarded"
        # Delete any assignment rows for this QC result
        await QcAssignmentRepo.delete_by_qc_result_id(db, qc.id)
        logger.info("Cascaded discard for episode %s: QC %s -> discarded, assignments deleted", episode.id, qc.id)
    else:
        # No QC yet -- create one with discarded status (belt-and-suspenders)
        await ensure_qc_result(db, episode)

    await sync_completed_count(db, episode.collection_id)


# ---------------------------------------------------------------------------
# ROADMAP-required lifecycle entry points
# ---------------------------------------------------------------------------
# These are the three canonical episode lifecycle functions that the ROADMAP
# success criteria require to be importable from this module.  They extract
# the inline business logic from the episodes router into reusable,
# framework-independent orchestrators.

async def create_episode(
    db: AsyncSession,
    *,
    collection_id: str,
    **episode_kwargs,
) -> Episode:
    """Create a new episode with lifecycle hooks.

    - Blocks creation if the collection is archived
    - Auto-transitions collection from 'assigned' to 'in_progress' on first episode
    - Triggers QC for discarded episodes (ensure_qc_result handles status gate)

    Returns the created Episode ORM instance. Caller is responsible for commit.
    """
    collection = await CollectionRepo.get(db, collection_id)
    if collection and collection.is_archived:
        raise ValueError("Cannot create episodes in an archived collection")

    episode = await EpisodeRepo.create(
        db, collection_id=collection_id, **episode_kwargs
    )
    await ensure_qc_result(db, episode)

    # Auto-transition: assigned -> in_progress on first episode
    if collection and collection.status == "assigned":
        collection.status = "in_progress"
        logger.info(
            "Auto-transitioned collection %s: assigned -> in_progress", collection.id
        )

    # Sync counter when created directly as "completed" (station sync path)
    if episode.status == "completed":
        await sync_completed_count(db, collection_id)

    return episode


async def complete_episode(
    db: AsyncSession,
    episode: Episode,
) -> int:
    """Handle cross-domain cascades when an episode is completed.

    Assumes the caller has already set episode.status = 'completed' and flushed.

    - Triggers QC result creation (ensure_qc_result)
    - Syncs the collection's completed_episodes counter
    - Auto-completes the collection if target met, triggering batch QC

    Returns the updated completed_episodes count for the collection.
    Caller is responsible for commit.
    """
    await ensure_qc_result(db, episode)

    completed_count = await sync_completed_count(db, episode.collection_id)

    # Auto-transition: in_progress -> completed when target met
    # Use FOR UPDATE to prevent two concurrent completions from both
    # triggering collection QC (race condition).
    from sqlalchemy import select
    from core.domains.collection.model import TaskCollection

    result = await db.execute(
        select(TaskCollection)
        .where(TaskCollection.id == episode.collection_id)
        .with_for_update()
    )
    collection = result.scalar_one_or_none()
    if (
        collection
        and collection.status == "in_progress"
        and collection.target_episodes > 0
        and completed_count >= collection.target_episodes
    ):
        collection.status = "completed"
        logger.info(
            "Auto-transitioned collection %s: in_progress -> completed (%d/%d)",
            collection.id, completed_count, collection.target_episodes,
        )
        await trigger_collection_qc(db, collection.id)

    return completed_count


async def discard_episode(
    db: AsyncSession,
    episode: Episode,
) -> None:
    """Handle cross-domain cascades when an episode is discarded.

    Assumes the caller has already set episode.status = 'discarded' and flushed.
    Delegates to cascade_episode_discard for QC cleanup and counter sync.
    Caller is responsible for commit.
    """
    await cascade_episode_discard(db, episode)


async def reassign_episode(
    db: AsyncSession,
    episode: Episode,
    destination_collection_id: str,
) -> Episode:
    """Move an episode to a different collection (for task reassignment).

    The caller is responsible for resolving the destination collection
    (e.g. get-or-create the __reassigned__ sentinel) and for commit.

    - Validates episode status (must be completed or flagged)
    - Updates collection_id and episode_index
    - Syncs completed_episodes counters on both old and new collections
    - Cleans up stale QC assignments
    """
    if episode.status not in ("completed", "flagged"):
        raise ValueError(
            f"Cannot reassign episode in '{episode.status}' status; "
            "only completed or flagged episodes can be reassigned"
        )

    old_collection_id = episode.collection_id

    new_index = await EpisodeRepo.next_episode_index(db, destination_collection_id)

    episode.collection_id = destination_collection_id
    episode.episode_index = new_index
    await db.flush()

    # Sync counters on both sides
    await sync_completed_count(db, old_collection_id)
    await sync_completed_count(db, destination_collection_id)

    # Clean up stale QC assignments (they reference the old task's reviewer pool)
    qc = await QcResultRepo.get_by_episode(db, episode.id)
    if qc is not None:
        await QcAssignmentRepo.delete_by_qc_result_id(db, qc.id)
        logger.info(
            "Reassigned episode %s: cleaned QC assignments for QcResult %s",
            episode.id, qc.id,
        )

    logger.info(
        "Reassigned episode %s from collection %s to %s (index=%d)",
        episode.id, old_collection_id, destination_collection_id, new_index,
    )
    return episode
