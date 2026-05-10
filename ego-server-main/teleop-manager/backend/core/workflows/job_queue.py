"""arq Redis connection pool and enqueue helpers.

Shared across services so that any service can enqueue background jobs
without importing another service module.
"""

from __future__ import annotations

import asyncio
import logging

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from core.infrastructure.config import settings

logger = logging.getLogger(__name__)

_arq_pool: ArqRedis | None = None

REDIS_CONNECT_TIMEOUT_S = 5


def get_redis_settings() -> RedisSettings:
    rs = RedisSettings.from_dsn(settings.redis_url)
    rs.conn_timeout = REDIS_CONNECT_TIMEOUT_S
    return rs


async def get_arq_pool() -> ArqRedis:
    global _arq_pool
    if _arq_pool is None:
        _arq_pool = await asyncio.wait_for(
            create_pool(get_redis_settings()),
            timeout=REDIS_CONNECT_TIMEOUT_S,
        )
    return _arq_pool


async def close_arq_pool() -> None:
    global _arq_pool
    if _arq_pool is not None:
        await _arq_pool.close()
        _arq_pool = None


async def enqueue_ingestion(job_id: str) -> None:
    pool = await get_arq_pool()
    await pool.enqueue_job("process_ingestion", job_id)


async def enqueue_video_sync(episode_id: str) -> None:
    """Enqueue episode video sync from facility MinIO to R2."""
    pool = await get_arq_pool()
    await pool.enqueue_job("process_video_sync", episode_id)


