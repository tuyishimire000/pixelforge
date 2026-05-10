"""Taskiq broker configuration with Redis for background pipeline execution.

Uses ListQueueBroker for reliable task queuing and RedisAsyncResultBackend
for task result storage with a 24-hour TTL.

The broker is initialized with taskiq-fastapi for dependency injection
in worker processes.
"""

from __future__ import annotations

import os

from taskiq_redis import ListQueueBroker, RedisAsyncResultBackend
import taskiq_fastapi

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")

result_backend = RedisAsyncResultBackend(
    redis_url=REDIS_URL,
    result_ex_time=86400,  # 24-hour TTL for task results
)

broker = ListQueueBroker(
    url=REDIS_URL,
).with_result_backend(result_backend)

# Init with FastAPI app for dependency injection in workers
taskiq_fastapi.init(broker, "gateway.main:app")
