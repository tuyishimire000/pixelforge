"""Task stats, dataset aggregation trigger, and QC distribution.

Extracted from api/routers/tasks.py inline logic.
All functions accept AsyncSession as first parameter.
"""
import asyncio
import logging
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.workflows.dataset_aggregation import run_sync
from core.repository import (
    CollectionOperatorRepo,
    CollectionRepo,
    QcAssignmentRepo,
    QcResultRepo,
    TaskDatasetRepo,
    TaskRepo,
    TaskVocabularyRepo,
    UserRepo,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Sentinel collection helpers
# ---------------------------------------------------------------------------

QC_SENTINEL_NAME = "__qc_reviewers__"
ANNOTATOR_SENTINEL_NAME = "__annotators__"
REASSIGNED_SENTINEL_NAME = "__reassigned__"


def sentinel_name_for_task(task) -> str:
    """Get the sentinel collection name for a task's assignee pool."""
    if task.task_type == "qc_review":
        return QC_SENTINEL_NAME
    return ANNOTATOR_SENTINEL_NAME


async def get_or_create_sentinel(db: AsyncSession, task_id: str, sentinel_name: str = QC_SENTINEL_NAME):
    """Find or create a sentinel collection for a task's assignee pool."""
    sentinel = await CollectionRepo.get_sentinel(db, task_id, sentinel_name)
    if sentinel is None:
        sentinel = await CollectionRepo.create(
            db,
            task_id=task_id,
            name=sentinel_name,
            target_episodes=0,
            status="assigned",
        )
    return sentinel


async def get_or_create_reassigned_collection(db: AsyncSession, task_id: str):
    """Find or create the __reassigned__ sentinel collection for a task."""
    return await get_or_create_sentinel(db, task_id, REASSIGNED_SENTINEL_NAME)


async def get_assignee_ids(db: AsyncSession, task_id: str, sentinel_name: str) -> list[str]:
    """Get assignee IDs from a task's sentinel collection."""
    sentinel = await CollectionRepo.get_sentinel(db, task_id, sentinel_name)
    if sentinel is None:
        return []
    return await CollectionOperatorRepo.list_operator_ids(db, sentinel.id)


# ---------------------------------------------------------------------------
# Task stats
# ---------------------------------------------------------------------------


async def get_task_stats(db: AsyncSession, task_id: str) -> dict:
    """Compute comprehensive task statistics.

    Returns a dict with collection, episode, QC stats, operators, stations,
    and total duration.

    Raises ValueError if task not found.
    """
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise ValueError("Task not found")

    stats = await TaskRepo.get_stats(db, task_id)
    collections = stats["collections"]
    coll_ids = stats["coll_ids"]

    # Collection stats
    by_status: dict[str, int] = {}
    for c in collections:
        by_status[c.status] = by_status.get(c.status, 0) + 1
    collection_stats = {"total": len(collections), "by_status": by_status}

    if not coll_ids:
        return {"collections": collection_stats}

    # Episode target: sum from collections
    target_total = sum(c.target_episodes for c in collections)

    # Episode counts + duration
    row = stats["episode_stats"]
    episode_stats = {
        "target": target_total,
        "completed": row[0] or 0,
        "discarded": row[1] or 0,
    }
    total_duration = float(row[2] or 0.0)

    # QC stats
    qc_counts = stats["qc_counts"]
    qc_total = sum(v for k, v in qc_counts.items() if k != "discarded")
    qc_passed = qc_counts.get("needs_review", 0) + qc_counts.get("approved", 0)
    qc_stats = {
        "total": qc_total,
        "needs_review": qc_counts.get("needs_review", 0),
        "approved": qc_counts.get("approved", 0),
        "flagged": qc_counts.get("flagged", 0),
        "rejected": qc_counts.get("rejected", 0),
        "pending": qc_counts.get("pending", 0),
        "pass_rate": round(qc_passed / qc_total, 3) if qc_total > 0 else 0.0,
    }

    return {
        "collections": collection_stats,
        "episodes": episode_stats,
        "qc": qc_stats,
        "operators": stats["operators"],
        "stations": stats["stations"],
        "total_duration_secs": round(total_duration, 1),
    }


# ---------------------------------------------------------------------------
# Dataset aggregation trigger
# ---------------------------------------------------------------------------


async def trigger_aggregation(
    db: AsyncSession,
    *,
    task_id: str,
    collection_ids: list[str] | None = None,
    qc_filter: str = "approved_only",
) -> object:
    """Trigger dataset sync for a task (get-or-create pattern).

    Finds the live TaskDataset for the task or creates one with a stable
    s3_prefix.  Then kicks off an incremental sync.

    Raises ValueError if:
    - Task not found
    - Sync already in progress
    - No collections found
    """
    import re

    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise ValueError("Task not found")

    if collection_ids:
        resolved_ids = collection_ids
    else:
        resolved_ids = await CollectionRepo.list_non_cancelled_for_task(db, task_id)

    if not resolved_ids:
        raise ValueError("No collections found for this task")

    # Get-or-create: look for existing live dataset
    td = await TaskDatasetRepo.get_live_by_task(db, task_id)

    if td is not None:
        if td.status in ("syncing", "building", "queued"):
            raise ValueError("Dataset sync already in progress")
        # Existing ready or failed dataset — reset and re-sync
        td.status = "syncing" if td.total_episodes > 0 else "building"
        td.error_message = None
        td.source_collection_ids = resolved_ids
        td.qc_filter_used = qc_filter
        await db.flush()
    else:
        # Create new with stable s3_prefix
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", task.name.lower()).strip("-")[:60]
        td = await TaskDatasetRepo.create(
            db,
            task_id=task_id,
            status="building",
            source_collection_ids=resolved_ids,
            qc_filter_used=qc_filter,
            s3_prefix=f"datasets/{slug}",
            s3_bucket=None,
        )

    await db.commit()
    await db.refresh(td)

    run_inline = os.environ.get("AGGREGATION_MODE", "inline") == "inline"
    if run_inline:
        asyncio.create_task(run_sync(td.id))
        logger.info("Started inline dataset sync for task %s (dataset %s)", task_id, td.id)
    else:
        td.status = "queued"
        await db.commit()
        await db.refresh(td)
        logger.info("Queued dataset sync for task %s (dataset %s) -- waiting for worker", task_id, td.id)

    return td


# ---------------------------------------------------------------------------
# QC batch distribution
# ---------------------------------------------------------------------------


async def distribute_qc(
    db: AsyncSession,
    *,
    task_id: str,
    distributor_id: str,
) -> dict:
    """Distribute unassigned QC results to reviewers for a qc_review task.

    Implements batch-split: fetches unreviewed QC results from source tasks,
    round-robins them across assigned reviewers, skipping self-review.

    Caller is responsible for commit.

    Raises ValueError if:
    - Task not found or not qc_review type
    - No reviewers assigned
    - No reviewer collection found

    Returns dict with total_distributed, total_unassignable, reviewers.
    """
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise ValueError("Task not found")
    if task.task_type != "qc_review":
        raise ValueError("Task is not a QC review task")

    qc_config = task.qc_config or {}
    source_task_ids = qc_config.get("source_task_ids", [])
    source_collection_ids = qc_config.get("source_collection_ids", [])
    qc_filter = qc_config.get("qc_filter", "unreviewed")

    # Get reviewers
    reviewer_ids = await CollectionOperatorRepo.list_reviewer_ids_for_task(db, task_id)
    if not reviewer_ids:
        raise ValueError("No reviewers assigned. Add reviewers from the task detail page.")

    # Get unassigned QC results
    qc_rows = await QcResultRepo.list_unassigned_for_distribution(
        db,
        source_task_ids=source_task_ids or None,
        source_collection_ids=source_collection_ids or None,
        qc_filter=qc_filter,
    )

    # Load-balanced distribution, excluding self-review
    total_distributed = 0
    total_unassignable = 0
    assignment_counts: dict[str, int] = {rid: 0 for rid in reviewer_ids}

    qc_collection_id = await CollectionRepo.get_sentinel_id(db, task_id)
    if qc_collection_id is None:
        raise ValueError("No reviewer collection found for this QC task")

    for qc_result, episode in qc_rows:
        eligible = [
            rid for rid in reviewer_ids
            if not (episode.operator_id and rid == episode.operator_id)
        ]
        if not eligible:
            total_unassignable += 1
            continue

        best = min(eligible, key=lambda rid: assignment_counts[rid])
        await QcAssignmentRepo.create(
            db,
            collection_id=qc_collection_id,
            qc_result_id=qc_result.id,
            reviewer_id=best,
        )
        assignment_counts[best] += 1
        total_distributed += 1

    # Build reviewer summary with names
    reviewer_info = []
    if reviewer_ids:
        users = await UserRepo.list(db)
        user_map = {u.id: u.display_name or u.email for u in users if u.id in reviewer_ids}
        for rid in reviewer_ids:
            if assignment_counts[rid] > 0:
                reviewer_info.append({
                    "reviewer_id": rid,
                    "reviewer_name": user_map.get(rid, rid),
                    "assigned_count": assignment_counts[rid],
                })

    return {
        "total_distributed": total_distributed,
        "total_unassignable": total_unassignable,
        "reviewers": reviewer_info,
    }


# ---------------------------------------------------------------------------
# Task vocabulary requirement
# ---------------------------------------------------------------------------


async def require_task_labels(db: AsyncSession, task_id: str) -> list[dict]:
    """Merge labels from task vocabularies, raise ValueError if none found."""
    rows = await TaskVocabularyRepo.list_active_with_vocabulary(db, task_id)
    merged_labels: list[dict] = []
    seen_ids: set[str] = set()

    for tv, vocab in rows:
        if vocab.labels:
            for label in vocab.labels:
                label_id = label.get("id", "")
                if label_id not in seen_ids:
                    merged_labels.append(label)
                    seen_ids.add(label_id)

        if tv.extra_labels:
            for label in tv.extra_labels:
                label_id = label.get("id", "")
                if label_id not in seen_ids:
                    merged_labels.append(label)
                    seen_ids.add(label_id)

    if not merged_labels:
        raise ValueError("Task requires an action vocabulary before annotation can begin.")
    return merged_labels


# ---------------------------------------------------------------------------
# Auto-pipeline trigger (best-effort)
# ---------------------------------------------------------------------------


async def trigger_auto_pipeline(
    db: AsyncSession,
    episode_ids: list[str],
    user_id: str,
    config_override: dict | None = None,
) -> None:
    """Best-effort trigger ensemble runs for episodes.

    Creates EnsembleRun records and dispatches processing via taskiq.
    Silently fails if anything goes wrong (logs error but doesn't raise).
    """
    if not episode_ids:
        return

    try:
        from core.models import Episode, EnsembleRun
        from core.ensemble.schemas import PipelineConfig

        # Filter to only completed episodes
        result = await db.execute(
            select(Episode).where(Episode.id.in_(episode_ids))
        )
        found_episodes = {ep.id: ep for ep in result.scalars().all()}
        completed_episodes = [
            eid for eid, ep in found_episodes.items() if ep.status == "completed"
        ]

        if not completed_episodes:
            logger.debug(
                "Auto-pipeline skipped: no completed episodes among %s", episode_ids
            )
            return

        # Check that at least the required VLM adapters are configured
        from core.ensemble.adapters.registry import (
            MIN_REQUIRED_ADAPTERS,
            get_enabled_adapters,
        )

        adapters = get_enabled_adapters()
        if len(adapters) < MIN_REQUIRED_ADAPTERS:
            logger.debug(
                "Auto-pipeline skipped: only %d VLM adapters configured (need %d)",
                len(adapters),
                MIN_REQUIRED_ADAPTERS,
            )
            return

        # Build config snapshot
        config = PipelineConfig(**(config_override or {}))
        config_snapshot = config.model_dump()

        # Create ensemble runs
        run_ids = []
        for episode_id in completed_episodes:
            run = EnsembleRun(
                episode_id=episode_id,
                status="pending",
                config=config_snapshot,
                triggered_by=user_id,
            )
            db.add(run)
            await db.flush()
            run_ids.append(run.id)

        await db.commit()

        if run_ids:
            try:
                from core.workflows.tasks import process_batch_task

                await process_batch_task.kiq(
                    completed_episodes,
                    run_ids,
                    user_id,
                    config_snapshot,
                )
                logger.info(
                    "Auto-pipeline triggered %d ensemble runs for episodes: %s",
                    len(run_ids), completed_episodes,
                )
            except Exception as dispatch_error:
                logger.warning(
                    "Auto-pipeline: taskiq dispatch failed but runs created: %s",
                    dispatch_error,
                )

    except Exception:
        logger.exception(
            "Auto-pipeline failed for episodes %s (user %s)", episode_ids, user_id
        )
