"""Gateway application: composes all service routers behind a single FastAPI entry point.

Replaces api/main.py as THE production entry point. All 17 service routers are mounted
with correct prefixes matching the old monolith API URLs for frontend consumers.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from core.infrastructure.database import get_db
from core.middleware.exception_handlers import domain_exception_handler, global_exception_handler
from core.exceptions import DomainError
from core.middleware.rate_limit import limiter

# --- Service router imports (all 17 services + split routers) ---

from services.auth.routes import router as auth_router
from services.users.routes import router as users_router, me_router
from services.invitations.routes import router as invitations_router
from services.hardware.routes import router as hardware_router
from services.vocabularies.routes import router as vocabularies_router
from services.stations.routes import router as stations_router, ws_router
from services.tasks.routes import router as tasks_router
from services.trials.routes import router as trials_router
from services.episodes.routes import router as episodes_router
from services.sync.routes import router as sync_router
from services.uploads.routes import router as uploads_router
from services.collections.routes import router as collections_router
from services.qc.routes import router as qc_router
from services.annotations.routes import router as annotations_router
from services.assignments.routes import router as assignments_router
from services.ensemble.routes import router as ensemble_router
from services.dashboard.routes import router as dashboard_router
from services.facilities.routes import router as facilities_router
from services.ego.routes import router as ego_router
from services.dataset_analytics.routes import router as dataset_analytics_router
from services.schedules.routes import router as schedules_router

# --- Product routers (new prefix structure) ---

from products.teleop_manager.routes import router as teleop_manager_router
from products.station.routes import router as station_router
from products.cloud_server.routes import router as cloud_server_router

logger = logging.getLogger(__name__)


class DelegatingCORSMiddleware(CORSMiddleware):
    """Keep FastAPI-only attributes reachable when the app is CORS-wrapped."""

    def __getattr__(self, name: str):
        return getattr(self.app, name)


# --- Canonical service names for health reporting (17 logical services) ---

SERVICE_NAMES: list[str] = [
    "auth", "users", "invitations", "hardware", "vocabularies",
    "stations", "tasks", "trials", "episodes", "sync",
    "uploads", "collections", "qc", "annotations", "assignments",
    "ensemble", "dashboard", "facilities", "ego", "dataset-analytics",
    "schedules", "cloud-server",
]


# --- Heartbeat access log filter ---


class _HeartbeatAccessFilter(logging.Filter):
    """Drop 200 heartbeat lines from uvicorn access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "/heartbeat" in msg and '" 200' in msg:
            return False
        return True


logging.getLogger("uvicorn.access").addFilter(_HeartbeatAccessFilter())


# --- Lifespan: taskiq broker startup/shutdown ---


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Sentry: initialize error tracking (before anything else) ────────
    from core.infrastructure.config import settings as _settings
    if _settings.sentry_dsn:
        import sentry_sdk
        sentry_sdk.init(
            dsn=_settings.sentry_dsn,
            environment=_settings.environment,
            release=os.environ.get("BUILD_SHA", "unknown"),
            traces_sample_rate=0.1,
            profiles_sample_rate=0.1,
        )
        logger.info("Sentry initialized (environment=%s)", _settings.environment)

    # ── Preflight: check all external dependencies ──────────────────────
    from core.infrastructure.preflight import run_preflight
    from services.ego.schema_compat import ensure_ego_proxy_schema_compat

    preflight = await run_preflight()
    app.state.preflight = preflight
    for check in preflight.checks:
        if check.ok:
            logger.info("Preflight ✓ %s — %s (%.0fms)", check.name, check.detail, check.latency_ms)
        else:
            logger.warning("Preflight ✗ %s — %s", check.name, check.error)

    if not preflight.all_ok:
        failed = [c.name for c in preflight.checks if not c.ok]
        logger.warning("Preflight: %s unavailable — features depending on them will fail", ", ".join(failed))

    # ── Warm up DB connection pool ──────────────────────────────────────
    from core.infrastructure.database import engine

    try:
        await ensure_ego_proxy_schema_compat(engine)
        pool_size = engine.pool.size() if hasattr(engine.pool, "size") else 3
        conns = await asyncio.gather(
            *(engine.connect() for _ in range(pool_size)),
            return_exceptions=True,
        )
        for conn in conns:
            if not isinstance(conn, Exception):
                await conn.close()
        logger.info("Database connection pool warmed up (%d connections)", pool_size)
    except Exception as e:
        logger.warning("Database pool warmup failed: %s", e)

    _broker = None
    try:
        from core.ensemble.broker import broker as _broker
        if not _broker.is_worker_process:
            await _broker.startup()
    except Exception as e:
        logging.getLogger(__name__).warning(
            "Taskiq broker startup failed (ensemble pipeline unavailable): %s", e
        )
        _broker = None

    yield

    if _broker is not None:
        try:
            if not _broker.is_worker_process:
                await _broker.shutdown()
        except Exception as e:
            logging.getLogger(__name__).warning(
                "Taskiq broker shutdown error: %s", e
            )

    await engine.dispose()
    logger.info("Database engine disposed")


# --- Service registry: (name, prefix, router) ---

SERVICE_REGISTRY: list[tuple[str, str, object]] = [
    ("auth", "/api/v1/auth", auth_router),
    ("users", "/api/v1/users", users_router),
    ("me", "/api/v1/me", me_router),
    ("invitations", "/api/v1/invitations", invitations_router),
    ("hardware", "/api/v1", hardware_router),
    ("vocabularies", "/api/v1/vocabularies", vocabularies_router),
    ("stations", "/api/v1/stations", stations_router),
    ("ws", "/api/v1", ws_router),
    ("tasks", "/api/v1/tasks", tasks_router),
    ("trials", "/api/v1/trials", trials_router),
    ("episodes", "/api/v1/episodes", episodes_router),
    ("sync", "/api/v1/sync", sync_router),
    ("uploads", "/api/v1/dataset-uploads", uploads_router),
    ("collections", "/api/v1", collections_router),
    ("qc", "/api/v1/qc", qc_router),
    ("annotations", "/api/v1/annotations", annotations_router),
    ("assignments", "/api/v1/annotation-assignments", assignments_router),
    ("ensemble", "/api/v1/ensemble-runs", ensemble_router),
    ("dashboard", "/api/v1/dashboard", dashboard_router),
    ("facilities", "/api/v1/facilities", facilities_router),
    ("ego", "/api/v1/ego", ego_router),
    ("dataset-analytics", "/api/v1/dataset-analytics", dataset_analytics_router),
    ("schedules", "/api/v1/schedules", schedules_router),
    # Product routers (new prefix structure)
    ("teleop-manager", "/api/teleop-manager/v1", teleop_manager_router),
    ("station", "/api/station/v1", station_router),
    ("cloud-server", "/api/cloud-server/v1", cloud_server_router),
]


# --- Application factory ---


def create_app() -> FastAPI:
    app = FastAPI(title="Teleop Manager API", version="0.1.0", lifespan=lifespan, redirect_slashes=False)

    # Exception handlers: domain errors -> HTTP status codes, global catch-all
    app.add_exception_handler(DomainError, domain_exception_handler)
    app.add_exception_handler(Exception, global_exception_handler)

    # Rate limiting via shared limiter on app.state
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # Gzip: compress responses >= 500 bytes (outermost middleware runs last,
    # so add it before CORS so it wraps the final response)
    app.add_middleware(GZipMiddleware, minimum_size=500)

    # Mount all service routers
    for name, prefix, router in SERVICE_REGISTRY:
        app.include_router(router, prefix=prefix)
        logger.info("Mounted service: %s at %s", name, prefix)

    logger.info("Gateway started: %d services mounted", len(SERVICE_REGISTRY))

    # Health aggregation endpoint: public, no auth, no rate limit
    @app.get("/health")
    async def gateway_health():
        services = {name: "ok" for name in SERVICE_NAMES}
        overall = "ok" if all(v == "ok" for v in services.values()) else "unhealthy"
        return {"status": overall, "services": services}

    # Deep health check: verifies DB, Redis, and R2 connectivity.
    # Use as Railway healthcheck to keep Neon compute warm.
    @app.get("/health/deep")
    async def deep_health(db: AsyncSession = Depends(get_db)):
        from core.infrastructure.preflight import run_preflight

        await db.execute(text("SELECT 1"))
        report = await run_preflight()
        status = "ok" if report.all_ok else "degraded"
        return {"status": status, **report.to_dict()}

    # Version endpoint: returns build SHA and environment for deploy verification.
    @app.get("/health/version")
    async def health_version():
        from core.infrastructure.config import settings as _settings
        return {
            "sha": os.environ.get("BUILD_SHA", "unknown"),
            "deployed_at": os.environ.get("DEPLOY_TIMESTAMP", "unknown"),
            "environment": _settings.environment,
        }

    # Wrap the whole ASGI app so even unhandled 500s keep CORS headers.
    return DelegatingCORSMiddleware(
        app=app,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )


app = create_app()
