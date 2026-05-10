"""Facility API — on-site management plane for station provisioning and relay.

Runs as a standalone FastAPI app on the facility server (port 8100).
Not mounted into the cloud API gateway — this is a separate process.

Usage:
    PYTHONPATH=. uvicorn products.facility.main:app --host 0.0.0.0 --port 8100
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from products.facility.config import FacilitySettings, get_settings
from products.facility.db.sqlite_store import FacilityStore
from products.facility.routes import admin, credentials, discovery, ego, enrollment, health, sync, tasks
from products.facility.services.cloud_sync import CloudSync
from products.facility.services.mdns import FacilityMDNS
from products.facility.services.minio_admin import MinioAdmin
from products.facility.services.station_registry import StationRegistry

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


class DelegatingCORSMiddleware(CORSMiddleware):
    """Keep FastAPI-only attributes reachable when the app is CORS-wrapped."""

    def __getattr__(self, name: str):
        return getattr(self.app, name)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize all services on startup, tear down on shutdown."""
    settings: FacilitySettings = get_settings()
    facility_id = settings.ensure_facility_id()
    logger.info("Facility API starting — id=%s name=%s", facility_id, settings.facility_name)

    # 1. Open SQLite store
    store = FacilityStore(settings.sqlite_path)
    store.open()
    logger.info("SQLite store opened at %s", settings.sqlite_path)

    # 2. Initialize MinIO admin
    minio_admin = MinioAdmin(
        endpoint=settings.minio_endpoint,
        root_user=settings.minio_root_user,
        root_password=settings.minio_root_password,
        bucket=settings.minio_bucket,
        region=settings.minio_region,
    )

    # 3. Create station registry
    registry = StationRegistry(store=store, minio_admin=minio_admin, settings=settings)

    # 4. Start cloud sync
    cloud_sync = CloudSync(store=store, settings=settings)
    await cloud_sync.start()

    # 5. Start mDNS advertisement
    mdns: FacilityMDNS | None = None
    if settings.mdns_enabled:
        mdns = FacilityMDNS(
            facility_id=facility_id,
            facility_name=settings.facility_name,
            api_port=settings.port,
            lan_ip=settings.lan_ip,
        )
        import asyncio
        await asyncio.to_thread(mdns.start)

    # Attach to app state for route access
    app.state.settings = settings
    app.state.store = store
    app.state.minio_admin = minio_admin
    app.state.registry = registry
    app.state.cloud_sync = cloud_sync

    logger.info("Facility API ready — listening on :%d", settings.port)

    yield

    # Shutdown
    if mdns:
        mdns.stop()
    await cloud_sync.stop()
    store.close()
    logger.info("Facility API shutdown complete")


app = FastAPI(
    title="Teleop Facility API",
    version="1.0.0",
    lifespan=lifespan,
)

# Mount route modules
app.include_router(discovery.router, tags=["discovery"])
app.include_router(enrollment.router, tags=["enrollment"])
app.include_router(credentials.router, tags=["credentials"])
app.include_router(health.router, tags=["health"])
app.include_router(sync.router, tags=["sync"])
app.include_router(tasks.router, tags=["tasks"])
app.include_router(admin.router, tags=["admin"])
app.include_router(ego.router, tags=["ego"])

# Wrap the full ASGI app so error responses still include CORS headers.
app = DelegatingCORSMiddleware(
    app=app,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
