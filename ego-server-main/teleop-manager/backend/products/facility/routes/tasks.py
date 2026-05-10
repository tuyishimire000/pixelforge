"""Cached task list for offline task selection."""

from fastapi import APIRouter, Depends, Request

from products.facility.auth import verify_station_signature
from products.facility.models import CachedTask, StationAuth

router = APIRouter()


@router.get("/facility/tasks", response_model=list[CachedTask])
async def get_cached_tasks(
    request: Request,
    station: StationAuth = Depends(verify_station_signature),
) -> list[CachedTask]:
    """Return cached task list from the facility.

    Tasks are fetched from the cloud API periodically (every 5 min)
    and cached locally. When the cloud is unreachable, stations can
    still select from the cached list.
    """
    store = request.app.state.store
    cloud_sync = request.app.state.cloud_sync

    # Try to refresh if cache is stale
    age = await store.run(store.get_task_cache_age_secs)
    if age is None or age > request.app.state.settings.task_cache_ttl_secs:
        await cloud_sync.refresh_task_cache()

    tasks = await store.run(store.get_cached_tasks)
    return [CachedTask(**t) for t in tasks]
