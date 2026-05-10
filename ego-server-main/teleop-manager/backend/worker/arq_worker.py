"""arq worker process — cross-service background job runner.

This module lives outside `services/` because it orchestrates across
multiple service boundaries (ingestion, ego, sync), similar to how
`gateway/` orchestrates HTTP routing across services.

Start with:  arq worker.arq_worker.WorkerSettings
"""

from __future__ import annotations

import logging

from arq.connections import RedisSettings

from core.infrastructure.config import settings
from core.infrastructure.database import async_session_factory
from core.workflows.video_sync import sync_episode_to_r2
from services.ingestion.workflows import run_ingestion

logger = logging.getLogger(__name__)


async def process_ingestion(ctx: dict, job_id: str) -> None:  # noqa: ARG001
    """arq task: runs the full ingestion pipeline for a single job."""
    logger.info("Starting ingestion job %s", job_id)
    async with async_session_factory() as db:
        try:
            await run_ingestion(db, job_id)
            logger.info("Completed ingestion job %s", job_id)
        except Exception:
            logger.exception("Unhandled error in ingestion job %s", job_id)
            raise


async def process_video_sync(ctx: dict, episode_id: str) -> None:  # noqa: ARG001
    """arq task: sync episode video from facility MinIO to R2."""
    logger.info("Starting video sync for episode %s", episode_id)
    async with async_session_factory() as db:
        try:
            success = await sync_episode_to_r2(db, episode_id)
            if success:
                logger.info("Video sync completed for episode %s", episode_id)
            else:
                logger.warning("Video sync returned False for episode %s", episode_id)
        except Exception:
            logger.exception("Unhandled error in video sync for episode %s", episode_id)
            raise


class WorkerSettings:
    """arq worker configuration."""

    functions = [
        process_ingestion,
        process_video_sync,
    ]
    cron_jobs = []
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 16
    job_timeout = 3600
    max_tries = 3
    health_check_interval = 30
