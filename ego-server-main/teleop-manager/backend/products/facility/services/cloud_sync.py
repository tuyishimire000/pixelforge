"""Background cloud sync — drains the sync queue and forwards to the cloud API.

Runs as an asyncio background task during the facility API lifespan.
Uses at-least-once delivery with idempotency keys to prevent duplicates.
"""

import asyncio
import json
import logging

import httpx

from products.facility.config import FacilitySettings
from products.facility.db.sqlite_store import FacilityStore

logger = logging.getLogger(__name__)

MAX_RETRIES = 10


class CloudSync:
    """Drains cloud_sync_queue and forwards payloads to the cloud API."""

    def __init__(self, store: FacilityStore, settings: FacilitySettings):
        self._store = store
        self._settings = settings
        self._task: asyncio.Task | None = None
        self._client: httpx.AsyncClient | None = None
        self._consecutive_failures: int = 0

    async def start(self) -> None:
        """Start the background sync loop."""
        self._client = httpx.AsyncClient(
            base_url=self._settings.cloud_api_url,
            headers={"X-Facility-Secret": self._settings.cloud_api_secret},
            timeout=30.0,
        )
        self._task = asyncio.create_task(self._sync_loop())
        logger.info("Cloud sync started (interval=%ds)", self._settings.sync_interval_secs)

    async def stop(self) -> None:
        """Stop the background sync loop."""
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._client:
            await self._client.aclose()
        logger.info("Cloud sync stopped")

    async def check_cloud_reachable(self) -> bool:
        """Check if the cloud API is reachable."""
        if not self._client:
            return False
        try:
            resp = await self._client.get("/health", timeout=5.0)
            return resp.status_code == 200
        except Exception:
            return False

    async def push_now(self, op: str, station_id: str, payload: dict, idempotency_key: str) -> bool:
        """Try to push immediately to cloud. Returns True if synced, False if queued."""
        if not self._client or not self._settings.cloud_api_secret:
            return False

        try:
            synced = await self._forward_to_cloud(op, station_id, payload, idempotency_key)
            return synced
        except Exception:
            logger.debug("Immediate cloud push failed, item is queued for retry")
            return False

    async def refresh_task_cache(self) -> bool:
        """Fetch tasks from cloud API and cache locally."""
        if not self._client:
            return False
        try:
            resp = await self._client.get("/api/v1/tasks", timeout=10.0)
            if resp.status_code == 200:
                tasks = resp.json()
                if isinstance(tasks, dict) and "items" in tasks:
                    tasks = tasks["items"]
                await self._store.run(self._store.upsert_cached_tasks, tasks)
                logger.debug("Cached %d tasks from cloud", len(tasks))
                return True
        except Exception:
            logger.debug("Failed to refresh task cache from cloud")
        return False

    async def _sync_loop(self) -> None:
        """Main sync loop — runs every sync_interval_secs."""
        while True:
            try:
                await asyncio.sleep(self._settings.sync_interval_secs)
                await self._drain_queue()
                # Exponential backoff on consecutive cloud failures
                if self._consecutive_failures > 0:
                    backoff = min(2 ** self._consecutive_failures, 300)
                    logger.warning(
                        "Cloud sync backing off %ds after %d consecutive failures",
                        backoff, self._consecutive_failures,
                    )
                    await asyncio.sleep(backoff)
                await self._maybe_refresh_tasks()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Cloud sync loop error")

    async def _drain_queue(self) -> None:
        """Process pending items in the sync queue."""
        items = await self._store.run(self._store.get_pending_sync_items, limit=50)
        if not items:
            return

        logger.debug("Draining %d sync queue items", len(items))
        for item in items:
            try:
                payload = json.loads(item["payload_json"])
                synced = await self._forward_to_cloud(
                    item["op"], item["station_id"], payload, item["idempotency_key"]
                )
                if synced:
                    await self._store.run(self._store.mark_sync_success, item["id"])
                else:
                    await self._handle_retry(item)
            except Exception:
                logger.exception("Failed to sync item %s", item["id"])
                await self._handle_retry(item)

    async def _handle_retry(self, item: dict) -> None:
        if item["attempt_count"] >= MAX_RETRIES:
            logger.error(
                "Sync item %s exceeded max retries, marking dead", item["id"]
            )
            await self._store.run(self._store.mark_sync_dead, item["id"])
        else:
            await self._store.run(self._store.mark_sync_failed, item["id"])

    async def _forward_to_cloud(
        self, op: str, station_id: str, payload: dict, idempotency_key: str
    ) -> bool:
        """Forward a sync item to the cloud API. Returns True on success."""
        if not self._client:
            return False

        endpoint = self._op_to_endpoint(op)
        if not endpoint:
            logger.warning("Unknown sync op: %s", op)
            return False

        body = {
            "station_id": station_id,
            "payload": payload,
            "idempotency_key": idempotency_key,
        }

        try:
            resp = await self._client.post(endpoint, json=body, timeout=15.0)
            if resp.status_code in (200, 201, 409):
                # 409 = idempotent duplicate, treat as success
                self._consecutive_failures = 0
                return True
            logger.warning(
                "Cloud API returned %d for %s: %s",
                resp.status_code, endpoint, resp.text[:200],
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                self._consecutive_failures += 1
            return False
        except httpx.ConnectError:
            self._consecutive_failures += 1
            logger.debug("Cloud API unreachable")
            return False

    def _op_to_endpoint(self, op: str) -> str | None:
        mapping = {
            "heartbeat": "/api/v1/stations/internal/heartbeat",
            "episode_complete": "/api/v1/episodes/internal/sync",
            "episode_metadata": "/api/v1/episodes/internal/sync",
            "station_registered": "/api/v1/stations/internal/sync",
            "ego_dataset_created": "/api/v1/ego/internal/dataset-sync",
            "ego_episode_uploaded": "/api/v1/ego/internal/episode-sync",
        }
        return mapping.get(op)

    async def _maybe_refresh_tasks(self) -> None:
        """Refresh task cache if stale."""
        age = await self._store.run(self._store.get_task_cache_age_secs)
        if age is None or age > self._settings.task_cache_ttl_secs:
            await self.refresh_task_cache()
