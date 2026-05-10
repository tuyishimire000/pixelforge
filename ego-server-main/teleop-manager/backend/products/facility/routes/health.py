"""Health check endpoint."""

import asyncio
import shutil

from fastapi import APIRouter, Request

from products.facility.models import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """Comprehensive health check: MinIO + SQLite + cloud connectivity."""
    settings = request.app.state.settings
    store = request.app.state.store
    minio_admin = request.app.state.minio_admin
    cloud_sync = request.app.state.cloud_sync

    # MinIO health (sync network call → run off event loop)
    minio_ok = "ok"
    try:
        healthy = await asyncio.to_thread(minio_admin.check_health)
        if not healthy:
            minio_ok = "error"
    except Exception:
        minio_ok = "error"

    # SQLite health (also caches result for the response)
    sqlite_ok = "ok"
    station_count = 0
    try:
        station_count = await store.run(store.count_stations)
    except Exception:
        sqlite_ok = "error"

    # Cloud connectivity
    cloud_ok = "unreachable"
    try:
        if await cloud_sync.check_cloud_reachable():
            cloud_ok = "ok"
    except Exception:
        pass

    # Disk usage on MinIO data path
    disk_usage_pct = 0.0
    disk_warning = False
    try:
        usage = shutil.disk_usage(settings.data_dir)
        disk_usage_pct = round((usage.used / usage.total) * 100, 1)
        disk_warning = disk_usage_pct > 90
    except OSError:
        pass

    # Overall status
    if minio_ok != "ok" or sqlite_ok != "ok" or disk_usage_pct > 95:
        overall = "unhealthy"
    elif cloud_ok != "ok" or disk_warning:
        overall = "degraded"
    else:
        overall = "healthy"

    return HealthResponse(
        status=overall,
        minio=minio_ok,
        sqlite=sqlite_ok,
        cloud=cloud_ok,
        enrolled_stations=station_count,
        facility_id=settings.ensure_facility_id(),
        disk_usage_percent=disk_usage_pct,
        disk_warning=disk_warning,
    )
