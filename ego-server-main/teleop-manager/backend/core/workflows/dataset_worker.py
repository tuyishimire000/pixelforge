"""Standalone dataset aggregation worker.

Polls the database for queued TaskDataset records, claims them atomically
(SELECT FOR UPDATE SKIP LOCKED), and runs the sync. Deployed as a separate
Railway service alongside the API.

For facility (on-premises) deployments, see the HTTP-polling worker at
products/facility_manager/worker/main.py instead.

Usage:
    python -m core.workflows.dataset_worker
"""
import asyncio
import logging
import os
import signal
import time
from datetime import datetime, timedelta, timezone

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dataset-worker")

POLL_INTERVAL = int(os.environ.get("DATASET_WORKER_POLL_INTERVAL", "15"))
STALE_THRESHOLD_MINUTES = 30

_shutdown = asyncio.Event()


def _handle_signal(sig, _frame):
    logger.info("Received %s, shutting down...", signal.Signals(sig).name)
    _shutdown.set()


async def _recover_stale_jobs():
    """Reset building jobs older than threshold back to queued (crash recovery)."""
    from core.infrastructure.database import async_session_factory
    from core.domains.task_dataset.model import TaskDataset
    from sqlalchemy import select

    threshold = datetime.now(timezone.utc) - timedelta(minutes=STALE_THRESHOLD_MINUTES)
    async with async_session_factory() as db:
        result = await db.execute(
            select(TaskDataset)
            .where(
                TaskDataset.status == "building",
                TaskDataset.updated_at < threshold,
            )
            .with_for_update(skip_locked=True)
        )
        stale = result.scalars().all()
        for td in stale:
            td.status = "queued"
            logger.warning("Recovered stale job %s back to queued", td.id)
        if stale:
            await db.commit()
            logger.info("Recovered %d stale jobs", len(stale))


async def _worker_loop():
    """Main poll loop: claim a queued job, run sync, repeat."""
    from core.infrastructure.database import async_session_factory
    from core.repository import TaskDatasetRepo
    from core.workflows.dataset_aggregation import run_sync

    logger.info("Dataset worker started (poll every %ds)", POLL_INTERVAL)

    while not _shutdown.is_set():
        try:
            # Claim one job atomically
            async with async_session_factory() as db:
                claimed = await TaskDatasetRepo.claim_queued(db, limit=1)
                await db.commit()

            if not claimed:
                # No work — wait before polling again
                try:
                    await asyncio.wait_for(_shutdown.wait(), timeout=POLL_INTERVAL)
                except asyncio.TimeoutError:
                    pass
                continue

            td = claimed[0]
            logger.info("Claimed dataset %s (task %s)", td.id, td.task_id)

            start = time.monotonic()
            try:
                await run_sync(td.id)
                elapsed = time.monotonic() - start
                logger.info("Dataset %s completed in %.1fs", td.id, elapsed)
            except Exception:
                elapsed = time.monotonic() - start
                logger.exception("Dataset %s failed after %.1fs", td.id, elapsed)
                # run_sync already marks the dataset as "failed" in its own
                # exception handler, so we just log and continue.

        except Exception:
            logger.exception("Worker poll error")
            try:
                await asyncio.wait_for(_shutdown.wait(), timeout=POLL_INTERVAL)
            except asyncio.TimeoutError:
                pass

    logger.info("Dataset worker stopped.")


async def main():
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    # Ensure all models are registered with SQLAlchemy metadata before any DB
    # operation. Without this, lazy imports in _recover_stale_jobs can trigger
    # FK resolution before the target tables (e.g. 'tasks') are registered.
    import core.models  # noqa: F401

    logger.info("Recovering stale jobs...")
    await _recover_stale_jobs()

    await _worker_loop()


if __name__ == "__main__":
    asyncio.run(main())
