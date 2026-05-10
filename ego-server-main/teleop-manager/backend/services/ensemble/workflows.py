"""Ensemble batch trigger and retry.

Extracted from api/routers/ensemble_runs.py inline logic.
All functions accept AsyncSession as first parameter.

Re-exports run_ensemble_pipeline from core.ensemble.pipeline so that
core.tasks can import it from the core layer.
"""
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from core.ensemble.pipeline import run_ensemble_pipeline  # noqa: F401
from core.repository import EnsembleRunRepo, EpisodeRepo

logger = logging.getLogger(__name__)


async def trigger_batch(
    db: AsyncSession,
    *,
    episode_ids: list[str],
    triggered_by: str,
    config_override: dict | None = None,
) -> dict:
    """Trigger ensemble pipeline for selected episodes (manual batch).

    Creates one EnsembleRun per episode and dispatches processing via taskiq.
    If taskiq dispatch fails, runs are still created with status='pending'.

    Caller is responsible for pre-validation (episodes exist, completed status,
    adapter count). Caller is responsible for commit before calling.

    Raises ValueError if episode_ids is empty.

    Returns dict with run_ids, episode_count, message, dispatch_warning.
    """
    if not episode_ids:
        raise ValueError("episode_ids must not be empty")

    # Validate all episodes exist and are in 'completed' status
    episodes = await EpisodeRepo.list(db)
    found_episodes = {ep.id: ep for ep in episodes if ep.id in episode_ids}

    missing = [eid for eid in episode_ids if eid not in found_episodes]
    if missing:
        raise ValueError(f"Episodes not found: {missing}")

    not_completed = [
        eid for eid, ep in found_episodes.items() if ep.status != "completed"
    ]
    if not_completed:
        raise ValueError(f"Episodes not in 'completed' status: {not_completed}")

    # Build config snapshot
    from core.ensemble.schemas import PipelineConfig

    config = PipelineConfig(**(config_override or {}))
    config_snapshot = config.model_dump()

    # Create runs
    run_ids: list[str] = []
    for episode_id in episode_ids:
        run = await EnsembleRunRepo.create(
            db,
            episode_id=episode_id,
            status="pending",
            config=config_snapshot,
            triggered_by=triggered_by,
        )
        run_ids.append(run.id)

    await db.commit()

    # Dispatch to taskiq (graceful degradation if Redis is down)
    dispatch_warning = ""
    try:
        from core.workflows.tasks import process_batch_task

        await process_batch_task.kiq(
            episode_ids,
            run_ids,
            triggered_by,
            config_override,
        )
    except Exception as e:
        logger.warning(
            "Taskiq dispatch failed for batch (runs created but not queued): %s", e
        )
        dispatch_warning = " WARNING: Task dispatch failed -- runs created but not queued. Retry when Redis is available."

    message = f"Triggered ensemble pipeline for {len(episode_ids)} episode(s).{dispatch_warning}"
    return {
        "run_ids": run_ids,
        "episode_count": len(episode_ids),
        "message": message,
    }


async def retry_ensemble_run(
    db: AsyncSession,
    episode_id: str,
) -> object:
    """Retry the most recent failed run for an episode.

    Resets the run to 'pending' status, increments retry_count, and
    re-dispatches to taskiq.

    Raises ValueError if no failed run found.

    Caller is responsible for commit.

    Returns the updated run.
    """
    run = await EnsembleRunRepo.get_latest_failed_for_episode(db, episode_id)
    if run is None:
        raise ValueError(f"No failed ensemble run found for episode {episode_id}")

    run.status = "pending"
    run.retry_count = run.retry_count + 1
    run.error_message = None
    run.started_at = None
    run.completed_at = None
    await db.commit()
    await db.refresh(run)

    # Re-dispatch to taskiq
    try:
        from core.workflows.tasks import process_episode_task

        await process_episode_task.kiq(episode_id, run.id)
    except Exception as e:
        logger.warning("Taskiq dispatch failed on retry (run reset to pending): %s", e)

    return run
