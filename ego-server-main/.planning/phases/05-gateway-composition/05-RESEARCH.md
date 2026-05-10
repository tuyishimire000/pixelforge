# Phase 5: Gateway Composition - Research

**Researched:** 2026-02-21
**Domain:** FastAPI gateway composition, route mounting, CORS, rate limiting, health aggregation
**Confidence:** HIGH

## Summary

Phase 5 composes all 17 extracted services into a single `gateway/main.py` using FastAPI's `include_router()` with per-service prefixes. The critical architectural decision -- using `include_router` instead of `app.mount()` -- is locked and correct: `include_router` keeps all routes within the same ASGI application scope, meaning `request.app` references the gateway app. This is essential because slowapi's rate limiter resolves via `request.app.state.limiter`, which would break with `app.mount()` (mounted sub-apps get their own ASGI scope where `request.app` points to the sub-app, not the gateway).

The primary complexity lies in prefix mapping. The old monolith had 21 routers with explicit `/api/v1/{domain}` prefixes. Phase 4 consolidated these into 17 service routers without prefixes. The gateway must re-assign these prefixes via `include_router(router, prefix="/api/v1/{domain}")` to preserve all existing frontend URLs. Three services have non-trivial prefix requirements: (1) the hardware service merges three old routers with different prefixes (`/api/v1/camera-modules`, `/api/v1/robot-configs`, `/api/v1/models`) into one router with path-embedded prefixes -- it needs prefix `/api/v1`; (2) the users service merges the old `users` and `me` routers, with `/me/` paths needing to resolve at `/api/v1/me/` not `/api/v1/users/me/`; (3) the collections service has `/collections` and `/my/collections` paths, needing prefix `/api/v1` not `/api/v1/collections`. The WebSocket in stations needs to resolve at `/api/v1/ws`, which means the stations router is mounted at `/api/v1/stations` and the WS endpoint path `/ws` becomes `/api/v1/stations/ws` -- but the frontend calls `/api/v1/ws`. This requires either moving the WS endpoint to a separate router or adjusting the path.

**Primary recommendation:** Use `include_router()` with explicit prefix per service. Handle multi-prefix services (hardware, users, collections) by mounting at `/api/v1` since they already include sub-domain paths in their route definitions. Move the WebSocket endpoint to its own router mounted at the gateway level.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Preserve exact same route prefixes the monolith uses today -- zero URL changes for API consumers
- Use `include_router()` (not `app.mount()`) -- services export routers, gateway includes them with shared middleware and exception handling at the gateway level
- Gateway replaces the monolith entry point entirely -- `gateway/main.py` becomes THE app, old entry point is removed
- Services resolve their own dependencies (auth, DB, etc.) via core imports -- gateway just composes routers, does not inject shared dependencies
- Fail-fast: all 17 services must load successfully or the entire gateway refuses to start -- no partial deployments
- Log mounted services on startup -- list which services were registered and on what prefixes for debugging visibility
- Resources (DB pool, taskiq broker) stay where they currently are -- gateway does not own shared resource lifecycle
- Allow all origins (`Access-Control-Allow-Origin: *`) -- open API
- Rate limiting matches current monolith config -- no changes to existing behavior
- Strip any per-service CORS or rate limiting middleware added during Phase 4 -- gateway is the single source for these concerns
- CORS and rate limiting config sourced from `core.config`/settings -- consistent with the rest of the application
- Gateway `/health` calls each service's individual `/health` endpoint and aggregates results
- Response shape: `{"status": "ok", "services": {"auth": "ok", "users": "ok", ...}}` -- overall status plus per-service breakdown
- If any service reports unhealthy, gateway overall status is `"unhealthy"` -- binary, not degraded
- Health checks service availability only -- external dependencies (DB, S3, taskiq) are out of scope
- Health endpoint is public (no auth) -- accessible to load balancers, uptime monitors, k8s probes

### Claude's Discretion
- Service import/registration order -- Claude determines from codebase if ordering matters
- Exact exception handler configuration at gateway level
- Middleware ordering details

### Deferred Ideas (OUT OF SCOPE)
None -- discussion stayed within phase scope
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|-----------------|
| GATE-01 | `gateway/main.py` mounts all 17 services | Route prefix mapping table documented; `include_router()` pattern with per-service prefixes verified; multi-prefix services identified with solutions |
| GATE-02 | Gateway owns all infrastructure lifespan (DB pool, taskiq broker) | **CONTEXT.md overrides this**: user decided "Resources (DB pool, taskiq broker) stay where they currently are -- gateway does not own shared resource lifecycle." Taskiq broker lifespan code already exists in `api/main.py` and moves to gateway. `taskiq_fastapi.init()` app reference must change from `"api.main:app"` to `"gateway.main:app"`. DB pool is auto-managed by SQLAlchemy engine (no explicit lifespan needed). |
| GATE-03 | CORS, rate limiting configured at gateway level | No per-service CORS middleware exists (verified). Rate limiting uses shared `core.rate_limit.limiter` instances already. Gateway sets `app.state.limiter = limiter` and adds `RateLimitExceeded` handler. CORS configured once with `allow_origins=["*"]` per user decision. |
</phase_requirements>

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| FastAPI | >=0.115.0 | Gateway application framework | Already in use; `include_router()` is the canonical composition pattern |
| slowapi | >=0.1.9 | Rate limiting | Already in use; `Limiter` attaches to `app.state.limiter`, accessed via `request.app.state` |
| Starlette CORSMiddleware | (bundled) | CORS configuration | Already in use via `fastapi.middleware.cors.CORSMiddleware` |
| taskiq | ==0.12.1 | Background task broker | Already in use; broker lifespan managed in app lifespan context manager |
| taskiq-fastapi | (current) | FastAPI-taskiq integration | Already in use; `taskiq_fastapi.init(broker, "gateway.main:app")` for worker DI |
| uvicorn | >=0.30.0 | ASGI server | Already in use; entry point changes from `api.main:app` to `gateway.main:app` |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| httpx | >=0.27.0 | (Already present) | Not needed for gateway -- health checks are in-process function calls, not HTTP |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| `include_router()` | `app.mount()` | **Rejected by user.** Mount creates separate ASGI scope -- `request.app` points to sub-app, breaking `app.state.limiter`. Also creates separate OpenAPI docs per sub-app. |
| In-process health checks | HTTP health check calls (httpx) | Unnecessary overhead -- services are in the same process, direct function calls work |

**Installation:** No new dependencies required. All libraries already in `pyproject.toml`.

## Architecture Patterns

### Recommended Project Structure
```
gateway/
├── __init__.py
├── main.py              # FastAPI app, lifespan, middleware, router mounting, health
```

The gateway is intentionally minimal -- a single file. No service-level logic, no models, no schemas.

### Pattern 1: Router Composition with Prefix
**What:** Import each service's `router` and `include_router()` with the appropriate `/api/v1/{domain}` prefix.
**When to use:** All 17 services.
**Example:**
```python
# gateway/main.py
from services.auth.routes import router as auth_router
from services.stations.routes import router as stations_router

app.include_router(auth_router, prefix="/api/v1/auth")
app.include_router(stations_router, prefix="/api/v1/stations")
```

### Pattern 2: Multi-Prefix Services (Direct /api/v1 Mount)
**What:** Services whose routes span multiple legacy prefixes are mounted at `/api/v1` because they already include the sub-domain in their route paths.
**When to use:** Hardware (has `/camera-modules/...`, `/saved-robot-configs/...`, `/models/...`), Collections (has `/collections/...`, `/my/collections`).
**Example:**
```python
# hardware routes already have /camera-modules, /saved-robot-configs, /models in paths
app.include_router(hardware_router, prefix="/api/v1")
# collections routes already have /collections in paths
app.include_router(collections_router, prefix="/api/v1")
```

### Pattern 3: Users + Me Split
**What:** The users service merges two legacy routers (`/api/v1/users` and `/api/v1/me`). The routes use `/` for user CRUD and `/me/...` for operator self-service. To preserve both prefixes, either: (a) split the users `routes.py` to export two routers (a `users_router` and `me_router`), or (b) mount the single router at `/api/v1` with explicit route paths already containing `/users/...` and `/me/...`.

**Recommended approach:** Refactor users service to export two routers -- `users_router` (for `/`, `/{user_id}`, etc.) and `me_router` (for `/me/stats`, `/me/assignments`, etc.). Gateway mounts: `include_router(users_router, prefix="/api/v1/users")` and `include_router(me_router, prefix="/api/v1")`.

Actually, looking at the routes more carefully, users routes use:
- `/` and `/{user_id}` and `/me/*` paths

If mounted at `/api/v1/users`, the me paths become `/api/v1/users/me/stats` which does NOT match the frontend (`/api/v1/me/stats`).

**Solution:** Split users routes.py to export `router` (user CRUD routes) and `me_router` (operator self-service routes). Gateway mounts separately.

### Pattern 4: WebSocket Routing
**What:** The stations service contains a WebSocket at `/ws`. If stations is mounted at `/api/v1/stations`, the WS becomes `/api/v1/stations/ws`. But the frontend connects to `/api/v1/ws`.
**Solution:** Extract the WebSocket endpoint to a separate mini-router and mount it at the gateway level at `/api/v1`, or mount it as a standalone route.

### Pattern 5: Gateway Lifespan
**What:** The gateway lifespan manages the taskiq broker startup/shutdown. This code already exists in `api/main.py` and moves as-is.
**Example:**
```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    _broker = None
    try:
        from api.ensemble.broker import broker as _broker
        if not _broker.is_worker_process:
            await _broker.startup()
    except Exception as e:
        logger.warning("Taskiq broker startup failed: %s", e)
        _broker = None
    yield
    if _broker is not None:
        try:
            if not _broker.is_worker_process:
                await _broker.shutdown()
        except Exception as e:
            logger.warning("Taskiq broker shutdown error: %s", e)
```

### Pattern 6: Health Aggregation
**What:** Gateway `/health` endpoint calls each service's health check function and aggregates.
**Key detail:** Since services are in-process, the health check does NOT make HTTP calls. Instead, import and call each service's health function directly, or simply verify the router imported successfully (which is sufficient since the services have no external health probes per user decision).
**Example:**
```python
SERVICE_NAMES = ["auth", "users", "invitations", ...]

@app.get("/health")
async def gateway_health():
    services = {}
    for name in SERVICE_NAMES:
        services[name] = "ok"  # If import succeeded, service is available
    overall = "ok" if all(v == "ok" for v in services.values()) else "unhealthy"
    return {"status": overall, "services": services}
```

### Anti-Patterns to Avoid
- **Using `app.mount()` for services:** Creates separate ASGI scope; breaks `request.app.state.limiter`, separates OpenAPI docs, isolates exception handlers
- **Per-service CORS middleware:** CORS headers would be duplicated or conflicting; gateway is the single source
- **Per-service rate limiter instances on app.state:** Each sub-app would need its own `app.state.limiter`; gateway centralizes this
- **HTTP-based health checks to self:** Services are in-process; hitting `http://localhost:8000/api/v1/auth/health` from the gateway health endpoint is wasteful and creates a self-referencing HTTP loop

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Rate limiting | Custom middleware | `slowapi.Limiter` with `app.state.limiter` | Already in use; decorator-based, handles headers, 429 responses |
| CORS | Custom headers middleware | `CORSMiddleware` from Starlette | Handles preflight, credentials, expose-headers correctly |
| Taskiq broker lifecycle | Manual Redis connection management | `broker.startup()` / `broker.shutdown()` in lifespan | Broker manages its own connection pool |
| Route prefix assignment | String manipulation or reverse proxy | `include_router(router, prefix=...)` | Built-in FastAPI feature, handles path resolution correctly |

**Key insight:** The gateway is pure composition -- it creates nothing new. Every piece already exists in `api/main.py` or `core/`. The gateway just re-assembles them.

## Common Pitfalls

### Pitfall 1: slowapi `app.state.limiter` Not Found
**What goes wrong:** Routes that use `@limiter.limit()` fail with "no attribute 'limiter'" errors because the limiter isn't attached to the correct app.
**Why it happens:** `app.mount()` creates a new ASGI app scope. When a route decorated with `@limiter.limit()` handles a request, slowapi accesses `request.app.state.limiter`. If the route is in a mounted sub-app, `request.app` is the sub-app (which has no `limiter` on its state).
**How to avoid:** Use `include_router()` (which is the locked decision). `request.app` always refers to the gateway app.
**Warning signs:** 500 errors on rate-limited endpoints; AttributeError for `limiter` in logs.

### Pitfall 2: Prefix Collision Between Services
**What goes wrong:** Two services mounted at the same prefix create ambiguous route matching.
**Why it happens:** Hardware, collections, and users services have routes at `/api/v1` level. If multiple services are mounted at `/api/v1`, route paths like `/` could collide.
**How to avoid:** Services mounted at `/api/v1` must have fully-qualified path segments that don't overlap. Verify: hardware uses `/camera-modules/...`, `/saved-robot-configs/...`, `/models/...`; collections uses `/collections/...`, `/my/collections`; these don't collide.
**Warning signs:** Wrong handler being called for a route; 405 Method Not Allowed on valid routes.

### Pitfall 3: taskiq_fastapi.init() App Reference Mismatch
**What goes wrong:** Taskiq worker processes can't resolve FastAPI dependencies because the app reference string points to the old `api.main:app` instead of the new `gateway.main:app`.
**Why it happens:** `taskiq_fastapi.init(broker, "api.main:app")` is hardcoded in `api/ensemble/broker.py`. When the gateway replaces `api/main.py`, this string must be updated.
**How to avoid:** Update `broker.py` to reference `"gateway.main:app"`. Verify by running the taskiq worker and confirming it resolves the app.
**Warning signs:** Worker startup fails; "module not found" errors from taskiq worker.

### Pitfall 4: Exception Handlers Not Reaching Service Routes
**What goes wrong:** Domain exceptions (NotFoundError, ConflictError, etc.) aren't caught and result in 500 errors.
**Why it happens:** With `app.mount()`, exception handlers registered on the gateway don't apply to mounted sub-apps. With `include_router()` this is NOT a problem -- exception handlers registered on the gateway app apply to all included routes.
**How to avoid:** Use `include_router()` (locked decision) and register exception handlers on the gateway app. Remove `register_domain_handlers(app)` from service `app.py` files since those sub-apps are no longer used.
**Warning signs:** DomainError returning 500 instead of 404/409/403/422.

### Pitfall 5: Duplicate CORS Headers
**What goes wrong:** CORS headers appear twice in responses, potentially confusing browsers.
**Why it happens:** If both the gateway and a service app add CORSMiddleware, both add `Access-Control-Allow-Origin` headers.
**How to avoid:** Verify no service `app.py` adds CORSMiddleware (confirmed: none do currently). Gateway is the single source.
**Warning signs:** `Access-Control-Allow-Origin` header appears twice in response; browser CORS errors despite correct config.

### Pitfall 6: WebSocket Path Mismatch
**What goes wrong:** WebSocket connections fail because the path moved from `/api/v1/ws` to `/api/v1/stations/ws`.
**Why it happens:** The stations router has the WS at `/ws`. When mounted at `/api/v1/stations`, it becomes `/api/v1/stations/ws`. Frontend connects to `/api/v1/ws`.
**How to avoid:** Extract the WebSocket to its own router or include it at gateway level directly.
**Warning signs:** WebSocket connection refused; 404 on WS handshake.

### Pitfall 7: Users /me/ Path Mismatch
**What goes wrong:** Frontend calls `/api/v1/me/stats` but route resolves at `/api/v1/users/me/stats`.
**Why it happens:** The users router merges user CRUD (old prefix `/api/v1/users`) and me endpoints (old prefix `/api/v1/me`) into one router. If mounted at `/api/v1/users`, all routes get that prefix, including `/me/` routes.
**How to avoid:** Split users `routes.py` to export two routers. Mount user CRUD at `/api/v1/users` and me endpoints at `/api/v1/me`.
**Warning signs:** 404 on `/api/v1/me/stats`; frontend auth/profile calls fail.

## Code Examples

### Complete Gateway Main (Skeleton)
```python
"""Gateway: single entry point composing all 17 services."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from core.config import settings
from core.rate_limit import limiter
from core.exception_handlers import domain_exception_handler, global_exception_handler
from core.features.exceptions import DomainError

# Service routers
from services.auth.routes import router as auth_router
from services.users.routes import router as users_router  # or split exports
from services.invitations.routes import router as invitations_router
from services.hardware.routes import router as hardware_router
from services.vocabularies.routes import router as vocabularies_router
from services.stations.routes import router as stations_router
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

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Taskiq broker lifecycle (moved from api/main.py)
    _broker = None
    try:
        from api.ensemble.broker import broker as _broker
        if not _broker.is_worker_process:
            await _broker.startup()
    except Exception as e:
        logger.warning("Taskiq broker startup failed: %s", e)
        _broker = None
    yield
    if _broker is not None:
        try:
            if not _broker.is_worker_process:
                await _broker.shutdown()
        except Exception as e:
            logger.warning("Taskiq broker shutdown error: %s", e)


SERVICE_REGISTRY = [
    ("auth",          "/api/v1/auth",         auth_router),
    ("users",         "/api/v1/users",        users_router),
    # me_router would be separate if split
    ("invitations",   "/api/v1/invitations",  invitations_router),
    ("hardware",      "/api/v1",              hardware_router),      # multi-prefix
    ("vocabularies",  "/api/v1/vocabularies", vocabularies_router),
    ("stations",      "/api/v1/stations",     stations_router),
    ("tasks",         "/api/v1/tasks",        tasks_router),
    ("trials",        "/api/v1/trials",       trials_router),
    ("episodes",      "/api/v1/episodes",     episodes_router),
    ("sync",          "/api/v1/sync",         sync_router),
    ("uploads",       "/api/v1/dataset-uploads", uploads_router),
    ("collections",   "/api/v1",              collections_router),   # multi-prefix
    ("qc",            "/api/v1/qc",           qc_router),
    ("annotations",   "/api/v1/annotations",  annotations_router),
    ("assignments",   "/api/v1/annotation-assignments", assignments_router),
    ("ensemble",      "/api/v1/ensemble-runs", ensemble_router),
    ("dashboard",     "/api/v1/dashboard",    dashboard_router),
]


def create_app() -> FastAPI:
    app = FastAPI(title="Teleop Manager API", version="0.1.0", lifespan=lifespan)

    # Exception handlers
    app.add_exception_handler(DomainError, domain_exception_handler)
    app.add_exception_handler(Exception, global_exception_handler)

    # Rate limiting
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # CORS (gateway-level only)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Mount all services
    for name, prefix, router in SERVICE_REGISTRY:
        app.include_router(router, prefix=prefix)
        logger.info("Mounted service: %s at %s", name, prefix)

    # Aggregated health
    @app.get("/health")
    async def health():
        services = {name: "ok" for name, _, _ in SERVICE_REGISTRY}
        return {"status": "ok", "services": services}

    return app


app = create_app()
```

### Route Prefix Mapping (Complete)

Old monolith prefix -> New service -> Gateway prefix:

| Old Router | Old Prefix | New Service | Gateway Prefix | Notes |
|------------|-----------|-------------|----------------|-------|
| auth | `/api/v1/auth` | services/auth | `/api/v1/auth` | Direct map |
| users | `/api/v1/users` | services/users | `/api/v1/users` | User CRUD routes only |
| me | `/api/v1/me` | services/users | `/api/v1/me` | Needs split into separate me_router |
| invitations | `/api/v1/invitations` | services/invitations | `/api/v1/invitations` | Direct map |
| camera_modules | `/api/v1/camera-modules` | services/hardware | `/api/v1` | Routes have `/camera-modules` in path |
| saved_robot_configs | `/api/v1/robot-configs` | services/hardware | `/api/v1` | Routes have `/saved-robot-configs` in path; frontend uses `/robot-configs` -- **verify path match** |
| models | `/api/v1/models` | services/hardware | `/api/v1` | Routes have `/models` in path |
| vocabularies | `/api/v1/vocabularies` | services/vocabularies | `/api/v1/vocabularies` | Direct map |
| stations | `/api/v1/stations` | services/stations | `/api/v1/stations` | Direct map (minus WS) |
| ws | `/api/v1/ws` | services/stations | `/api/v1` | WS at `/ws` path -- needs extraction |
| tasks | `/api/v1/tasks` | services/tasks | `/api/v1/tasks` | Direct map |
| trials | `/api/v1/trials` | services/trials | `/api/v1/trials` | Direct map |
| episodes | `/api/v1/episodes` | services/episodes | `/api/v1/episodes` | Direct map |
| sync | `/api/v1/sync` | services/sync | `/api/v1/sync` | Direct map |
| uploads | `/api/v1/dataset-uploads` | services/uploads | `/api/v1/dataset-uploads` | Direct map |
| collections | `/api/v1` | services/collections | `/api/v1` | Routes have `/collections` and `/my/collections` in paths |
| qc | `/api/v1/qc` | services/qc | `/api/v1/qc` | Direct map |
| annotations | `/api/v1/annotations` | services/annotations | `/api/v1/annotations` | Direct map |
| annotation_assignments | `/api/v1/annotation-assignments` | services/assignments | `/api/v1/annotation-assignments` | Direct map |
| ensemble_runs | `/api/v1/ensemble-runs` | services/ensemble | `/api/v1/ensemble-runs` | Direct map |
| dashboard | `/api/v1/dashboard` | services/dashboard | `/api/v1/dashboard` | Direct map |

**Services requiring special handling:**
1. **hardware** -- mounted at `/api/v1`, routes have `/camera-modules/...`, `/saved-robot-configs/...`, `/models/...`. BUT: frontend calls `/api/v1/robot-configs/...` while routes use `/saved-robot-configs/...` -- need to verify this mapping.
2. **users** -- must split into two routers (users CRUD + me endpoints)
3. **collections** -- mounted at `/api/v1`, routes have `/collections/...` and `/my/collections`
4. **stations/ws** -- WS endpoint needs separate routing to match `/api/v1/ws`

### Hardware Route Path Verification

The old `saved_robot_configs` router had prefix `/api/v1/robot-configs`. The new hardware routes use `/saved-robot-configs/...`. Frontend calls `/api/v1/robot-configs/...`. If hardware is mounted at `/api/v1`, the routes become `/api/v1/saved-robot-configs/...` which does NOT match the frontend's `/api/v1/robot-configs/...`.

**Action required:** Rename the hardware route paths from `/saved-robot-configs/...` to `/robot-configs/...` to match the old prefix, OR verify that the frontend actually uses `/saved-robot-configs/...` (research shows frontend uses `/robot-configs`).

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `api/main.py` monolith with inline router imports | `gateway/main.py` composing service routers | Phase 5 (now) | Single entry point preserved, clean separation |
| Router prefixes on `APIRouter(prefix=...)` | Prefix via `include_router(router, prefix=...)` | Phase 4->5 transition | Prefix assigned at composition time, not definition time |
| Per-service `app.py` as standalone FastAPI apps | Service `app.py` for standalone testing, gateway for production | Phase 4->5 | Gateway is THE production entry point |

**Deprecated/outdated:**
- `api/main.py` -- replaced by `gateway/main.py`. The old `api/main.py` was a transitional state; it will be removed.
- `taskiq_fastapi.init(broker, "api.main:app")` -- must update to `"gateway.main:app"`
- Individual service `app.py` files -- remain for standalone testing but are NOT the production entry point

## Open Questions

1. **Hardware route `/saved-robot-configs/...` vs frontend `/robot-configs/...`**
   - What we know: Old monolith used prefix `/api/v1/robot-configs`. New hardware routes use `/saved-robot-configs` in path.
   - What's unclear: Whether this was intentionally changed in Phase 4 or is a bug.
   - Recommendation: Verify by checking the frontend API calls against the route paths. If mismatch, rename routes in hardware service to `/robot-configs/...` during this phase.

2. **Service import order**
   - What we know: `include_router()` order shouldn't matter for route matching since each service has unique path prefixes.
   - What's unclear: Whether any startup side-effects depend on import order.
   - Recommendation: Import in the same order as the old `api/main.py` for consistency. No functional dependency on order.

3. **Station Tauri client uses `/api/v1/my/collections`**
   - What we know: Web frontend uses `/api/v1/collections`, Tauri station uses `/api/v1/my/collections`.
   - What's unclear: Whether the collections service's `/my/collections` path was the correct mapping for the station client.
   - Recommendation: Verify the collections route paths match both frontends during implementation.

4. **CORS `allow_origins=["*"]` vs `allow_credentials=True`**
   - What we know: User decided `allow_origins=["*"]`. The current monolith uses `allow_credentials=True` with specific origins.
   - What's unclear: Browsers reject `Access-Control-Allow-Credentials: true` when `Access-Control-Allow-Origin: *`. This is a spec requirement (the origin must be explicitly listed, not wildcard, when credentials are used).
   - Recommendation: Either use `allow_origins=["*"]` without `allow_credentials=True`, or keep the existing `settings.cors_origins` list with `allow_credentials=True`. Flag this for user decision during planning.

## Sources

### Primary (HIGH confidence)
- Codebase analysis: `api/main.py` (current monolith entry point)
- Codebase analysis: All 17 `services/*/routes.py` (route definitions without prefixes)
- Codebase analysis: All 17 `services/*/app.py` (standalone service apps)
- Codebase analysis: `core/rate_limit.py` (shared limiter instances)
- Codebase analysis: `core/exception_handlers.py` (domain exception handler factory)
- Codebase analysis: `api/ensemble/broker.py` (taskiq broker with `taskiq_fastapi.init`)
- Codebase analysis: `core/database.py` (engine and session factory)
- Codebase analysis: `core/config.py` (Settings with cors_origins, rate_limit_enabled)
- Codebase analysis: `frontend/webapp/src/lib/api-client.ts` (API base URL)
- Codebase analysis: `frontend/webapp/src/lib/api/*.ts` (all frontend API calls with `/api/v1/` prefixes)
- Codebase analysis: `frontend/station/src-tauri/src/api_client/` (station client API calls)
- Git history: Old router prefixes from `api/routers/*.py` (commit 9f037ce)
- [FastAPI Sub Applications - Mounts](https://fastapi.tiangolo.com/advanced/sub-applications/) - mount vs include_router differences
- [slowapi GitHub](https://github.com/laurentS/slowapi) - Limiter uses `request.app.state.limiter`

### Secondary (MEDIUM confidence)
- [slowapi issue #25](https://github.com/laurentS/slowapi/issues/25) - Limiter in modular apps with include_router
- [slowapi extension.py source](https://github.com/laurentS/slowapi/blob/master/slowapi/extension.py) - Confirms `request.app.state.limiter` pattern
- [taskiq-fastapi GitHub](https://github.com/taskiq-python/taskiq-fastapi) - `init(broker, app_path)` string reference
- [FastAPI APIRouter reference](https://fastapi.tiangolo.com/reference/apirouter/) - include_router parameters

### Tertiary (LOW confidence)
- Web search results on `request.app` ASGI scope differences between mount and include_router -- consistent with FastAPI docs but not directly from official source

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH - all libraries already in use, no new dependencies
- Architecture: HIGH - `include_router()` pattern is well-documented, prefix mapping derived from codebase analysis and git history
- Pitfalls: HIGH - identified from direct codebase analysis (slowapi source, ASGI scope behavior, route path analysis)
- Route prefix mapping: HIGH for direct-map services, MEDIUM for multi-prefix services (hardware, users, collections) -- requires careful verification during implementation

**Research date:** 2026-02-21
**Valid until:** 2026-03-21 (stable -- no library changes expected)
