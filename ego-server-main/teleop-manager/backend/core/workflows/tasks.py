"""Taskiq task definitions wrapping ensemble pipeline functions.

Provides background task wrappers importable from core:
- process_episode_task: single episode pipeline execution
- process_batch_task: multiple episodes with individual run tracking
- reconcile_batch_runs_task: poll provider batch jobs and finalize

The broker instance lives in core.ensemble.broker (initialized during
gateway lifespan). Task function bodies use core.infrastructure.database
and core.models exclusively.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from core.ensemble.broker import broker

logger = logging.getLogger(__name__)


@broker.task
async def process_episode_task(episode_id: str, run_id: str) -> dict:
    """Process a single episode through the ensemble VLM pipeline.

    Called by taskiq worker in background. Creates its own DB session
    using core.infrastructure.database.async_session_factory.

    Parameters
    ----------
    episode_id:
        UUID of the episode to process.
    run_id:
        UUID of the EnsembleRun tracking this execution.

    Returns
    -------
    dict
        ``{"status": "completed" | "batch_pending" | "failed", "run_id": str}``
    """
    from core.infrastructure.database import async_session_factory
    from core.ensemble.pipeline import run_ensemble_pipeline
    from core.models import EnsembleRun

    async with async_session_factory() as session:
        try:
            await run_ensemble_pipeline(episode_id, run_id, session)
            run = await session.get(EnsembleRun, run_id)
            status_value = run.status if run is not None else "completed"
            if status_value == "batch_pending":
                try:
                    await reconcile_batch_runs_task.kiq(run_ids=[run_id])
                except Exception as dispatch_exc:
                    logger.warning(
                        "Failed to dispatch reconcile_batch_runs_task for run=%s: %s",
                        run_id,
                        dispatch_exc,
                    )
            return {"status": status_value, "run_id": run_id}
        except Exception as e:
            logger.exception(
                "process_episode_task failed for episode=%s run=%s",
                episode_id,
                run_id,
            )
            # Mark run as failed if pipeline raises and hasn't already been marked
            run = await session.get(EnsembleRun, run_id)
            if run and run.status != "failed":
                run.status = "failed"
                run.error_message = str(e)
                await session.commit()
            raise


@broker.task
async def reconcile_batch_runs_task(
    run_ids: list[str] | None = None,
    limit: int = 200,
) -> dict:
    """Poll due provider batch jobs and finalize runs that become complete."""
    from core.infrastructure.database import async_session_factory
    from core.ensemble.pipeline import reconcile_batch_run
    from core.models import EnsembleRun

    target_run_ids = run_ids or []
    if not target_run_ids:
        async with async_session_factory() as session:
            stmt = (
                select(EnsembleRun.id)
                .where(EnsembleRun.status == "batch_pending")
                .order_by(EnsembleRun.created_at)
                .limit(max(1, int(limit)))
            )
            result = await session.execute(stmt)
            target_run_ids = [row[0] for row in result.all()]
    if not target_run_ids:
        return {"runs_seen": 0, "runs_pending": 0, "runs_completed": 0, "runs_failed": 0}

    summaries: list[dict] = []
    next_due_dt: datetime | None = None
    for run_id in target_run_ids:
        async with async_session_factory() as session:
            summary = await reconcile_batch_run(run_id=run_id, db_session=session)
        summaries.append(summary)
        next_poll_at = summary.get("next_poll_at")
        if next_poll_at:
            try:
                due = datetime.fromisoformat(str(next_poll_at).replace("Z", "+00:00"))
                if due.tzinfo is None:
                    due = due.replace(tzinfo=timezone.utc)
                due = due.astimezone(timezone.utc)
            except ValueError:
                due = None
            if due is not None and (next_due_dt is None or due < next_due_dt):
                next_due_dt = due

    pending_count = sum(1 for s in summaries if s.get("pending_adapters"))
    completed_count = sum(1 for s in summaries if s.get("status") == "completed")
    failed_count = sum(1 for s in summaries if s.get("status") == "failed")

    # Re-dispatch while any run still has provider batch jobs in-flight.
    if pending_count > 0:
        delay_secs = 5.0
        if next_due_dt is not None:
            now = datetime.now(timezone.utc)
            delay_secs = max(1.0, min(30.0, (next_due_dt - now).total_seconds()))
        await asyncio.sleep(delay_secs)
        try:
            await reconcile_batch_runs_task.kiq(
                run_ids=run_ids,
                limit=limit,
            )
        except Exception as dispatch_exc:
            logger.warning(
                "Failed to re-dispatch reconcile_batch_runs_task: %s",
                dispatch_exc,
            )

    return {
        "runs_seen": len(summaries),
        "runs_pending": pending_count,
        "runs_completed": completed_count,
        "runs_failed": failed_count,
    }


@broker.task
async def process_batch_task(
    episode_ids: list[str],
    run_ids: list[str] | None = None,
    triggered_by: str | None = None,
    config_override: dict | None = None,
) -> dict:
    """Process multiple episodes through the ensemble VLM pipeline.

    Dispatches one process_episode_task per episode.
    If run_ids are provided, reuses those runs; otherwise creates new runs.

    Parameters
    ----------
    episode_ids:
        List of episode UUIDs to process.
    run_ids:
        Optional pre-created run UUIDs (one per episode_id).
    triggered_by:
        Optional user UUID who triggered the batch.
    config_override:
        Optional PipelineConfig overrides as a dict.

    Returns
    -------
    dict
        ``{"dispatched": int, "run_ids": list[str]}``
    """
    from core.infrastructure.database import async_session_factory
    from core.ensemble.schemas import PipelineConfig
    from core.models import EnsembleRun

    config = PipelineConfig(**(config_override or {}))
    dispatched_run_ids: list[str] = []
    provided_run_ids = run_ids or []
    use_existing_runs = len(provided_run_ids) == len(episode_ids) and len(provided_run_ids) > 0

    async with async_session_factory() as session:
        for idx, episode_id in enumerate(episode_ids):
            if use_existing_runs:
                run_id = provided_run_ids[idx]
            else:
                run = EnsembleRun(
                    episode_id=episode_id,
                    status="pending",
                    config=config.model_dump(),
                    triggered_by=triggered_by,
                )
                session.add(run)
                await session.commit()
                await session.refresh(run)
                run_id = run.id

            dispatched_run_ids.append(run_id)

            # Dispatch individual episode task
            await process_episode_task.kiq(episode_id=episode_id, run_id=run_id)
            logger.info(
                "Dispatched process_episode_task for episode=%s run=%s",
                episode_id,
                run_id,
            )

    return {"dispatched": len(dispatched_run_ids), "run_ids": dispatched_run_ids}
