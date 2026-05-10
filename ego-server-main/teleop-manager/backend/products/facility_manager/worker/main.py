"""Aggregation worker — polls the API for queued jobs and runs them on-site.

This service runs at the facility (same LAN as MinIO) and handles dataset
aggregation that requires fast S3 access. It communicates with the cloud API
for job coordination.

Usage:
    python -m products.facility_manager.worker.main

Environment variables: see products/facility_manager/worker/config.py
"""
import asyncio
import logging
import signal
import time

import httpx

from products.facility_manager.worker.config import API_URL, API_SECRET, POLL_INTERVAL_SECS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("worker")

# Graceful shutdown
_shutdown = asyncio.Event()


def _handle_signal(sig, _frame):
    logger.info("Received %s, shutting down...", signal.Signals(sig).name)
    _shutdown.set()


async def _poll_and_run():
    """Main poll loop: claim a queued job, run aggregation, repeat."""
    if not API_SECRET:
        logger.error("WORKER_API_SECRET not set — cannot authenticate with API")
        return

    headers = {"X-Worker-Secret": API_SECRET}

    async with httpx.AsyncClient(base_url=API_URL, headers=headers, timeout=60) as client:
        logger.info("Worker started — polling %s every %ds", API_URL, POLL_INTERVAL_SECS)

        while not _shutdown.is_set():
            try:
                # Poll for queued jobs
                resp = await client.get("/api/v1/tasks/internal/aggregation-jobs", params={"status": "queued", "limit": 1})
                if resp.status_code != 200:
                    logger.warning("Poll failed: %s %s", resp.status_code, resp.text[:200])
                    await asyncio.sleep(POLL_INTERVAL_SECS)
                    continue

                jobs = resp.json().get("jobs", [])
                if not jobs:
                    await asyncio.sleep(POLL_INTERVAL_SECS)
                    continue

                job = jobs[0]
                td_id = job["id"]
                logger.info("Claimed job %s (task: %s)", td_id, job.get("task_id", "?"))

                # Claim: set status to building
                claim_resp = await client.patch(
                    f"/api/v1/tasks/internal/aggregation-jobs/{td_id}",
                    json={"status": "building"},
                )
                if claim_resp.status_code != 200:
                    logger.warning("Failed to claim job %s: %s", td_id, claim_resp.text[:200])
                    await asyncio.sleep(5)
                    continue

                # Run aggregation
                start = time.monotonic()
                try:
                    await _run_aggregation(td_id, client)
                    elapsed = time.monotonic() - start
                    logger.info("Job %s completed in %.1fs", td_id, elapsed)
                except Exception:
                    elapsed = time.monotonic() - start
                    logger.exception("Job %s failed after %.1fs", td_id, elapsed)
                    # Mark as failed via API
                    try:
                        await client.patch(
                            f"/api/v1/tasks/internal/aggregation-jobs/{td_id}",
                            json={"status": "failed", "error_message": "Worker aggregation failed"},
                        )
                    except Exception:
                        logger.exception("Failed to report failure for job %s", td_id)

            except httpx.HTTPError:
                logger.exception("HTTP error in poll loop")
                await asyncio.sleep(POLL_INTERVAL_SECS)
            except Exception:
                logger.exception("Unexpected error in poll loop")
                await asyncio.sleep(POLL_INTERVAL_SECS)


async def _run_aggregation(td_id: str, client: httpx.AsyncClient):
    """Run the actual aggregation for a task dataset.

    This imports and runs the same aggregation logic from the API codebase,
    but executes it locally (on-site) with direct LAN access to MinIO.
    """
    # Import here to avoid circular imports and allow the worker to share
    # the aggregation code with the API
    from core.workflows.dataset_aggregation import run_aggregation

    await run_aggregation(td_id)


async def main():
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    await _poll_and_run()
    logger.info("Worker stopped.")


if __name__ == "__main__":
    asyncio.run(main())
