# Phase 4: Service Extraction - Research

**Researched:** 2026-02-21
**Domain:** FastAPI sub-application architecture, modular monolith service extraction
**Confidence:** HIGH

## Summary

Phase 4 transforms 21 existing routers in `api/routers/` into 17 independent FastAPI sub-applications under `services/`. The core layer (models, repositories, features, schemas) is fully established from Phases 1-3 and provides all business logic, data access, and shared infrastructure. Each service will be a standalone `FastAPI()` instance with its own `routes.py`, `app.py`, and `GET /health` endpoint. Route handlers remain thin delegators -- they already delegate to `core.features.*` and `core.repository.*` from Phase 3 work.

The key architectural insight is that this is primarily an **import rewiring and packaging exercise**, not a logic extraction. The business logic is already in `core/features/`, the data access is in `core/repository/`, and routers are already thin HTTP-to-domain bridges. The work is: (1) create 17 service packages with `FastAPI()` apps, (2) move route definitions from `api/routers/*.py` to `services/*/routes.py`, (3) rewire imports from `api.*` to `core.*` where needed, (4) register exception handlers on each sub-app, (5) move schemas from `api/schemas/` into each service, and (6) delete `api/routers/`.

**Primary recommendation:** Extract services in three batched waves ordered by dependency complexity -- foundation services first (simple CRUD, few cross-domain imports), then data pipeline services (S3 operations, state machines), then analytics/intelligence services (complex queries, ensemble pipeline). Each service gets its own exception handler registration. Schemas stay in `api/schemas/` during Phase 4 and get moved per-service as needed -- aggressive schema relocation risks import breakage in tests and other routers mid-extraction.

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|-----------------|
| SRVC-01 | `services/auth/` -- login, JWT, refresh, password reset | Auth router is already thin delegator to `core.features.auth`. Move router to `services/auth/routes.py`, rewire `api.database` to `core.database`, `api.middleware.auth` to `core.auth_middleware`. Auth schemas from `api/schemas/auth.py`. |
| SRVC-02 | `services/users/` -- user CRUD, roles, profile (me) | Combines `users.py` and `me.py` routers. `me.py` is large (528 lines, shifts + assignments + QC feedback). Both delegate to `core.repository.*`. |
| SRVC-03 | `services/invitations/` -- email invitations | `invitations.py` delegates to `core.repository.InvitationRepo` and `core.features.email`. Uses `core.features.auth.create_access_token` for resend. |
| SRVC-04 | `services/stations/` -- station lifecycle, heartbeats, approval | `stations.py` uses `core.features.station_lifecycle` and `core.features.config_audit`. Has station signature auth via `api.middleware.station_auth`. |
| SRVC-05 | `services/hardware/` -- camera modules, robot configs, ML models | Combines `camera_modules.py`, `saved_robot_configs.py`, `models.py` routers. All pure CRUD with repos. |
| SRVC-06 | `services/tasks/` -- task definitions, config auditing | `tasks.py` is large (438 lines). Includes dataset aggregation, QC distribution, reviewer management. Uses `core.features.task_lifecycle`, `core.features.config_audit`, `core.features.compatibility`. |
| SRVC-07 | `services/collections/` -- collection lifecycle, operator assignments | `collections.py` uses `core.features.collection_lifecycle`. Prefix is `/api/v1` not `/api/v1/collections` -- routes use full paths like `/collections`, `/my/collections`. |
| SRVC-08 | `services/trials/` -- trial management | `trials.py` is small, pure CRUD with `core.repository.TrialRepo`. Uses `api.schemas.eval_criteria.derive_trial_result`. |
| SRVC-09 | `services/episodes/` -- episode lifecycle, S3 presigning | `episodes.py` uses `core.features.episode_lifecycle` and inline S3 presigning via `boto3`. Uses `api.config.MINIO_BUCKET, get_s3_config, get_s3_presign_config`. |
| SRVC-10 | `services/sync/` -- offline station batch sync | `sync.py` defines inline Pydantic schemas (`SyncOperation`, `SyncPushRequest`, `SyncPushResponse`). Uses `core.features.sync` and `api.middleware.station_auth.require_approved_station`. |
| SRVC-11 | `services/uploads/` -- dataset uploads, state machine | `uploads.py` uses S3 presigning, `core.features.upload_lifecycle`, and `api.config.MINIO_BUCKET`. |
| SRVC-12 | `services/qc/` -- quality control, Z-score analysis | `qc.py` is large (282 lines). Uses `core.features.qc_lifecycle`, S3 presigning, and multiple repos. |
| SRVC-13 | `services/annotations/` -- annotation CRUD, versioning | `annotations.py` uses `core.features.annotation_lifecycle` and `core.state_machines`. |
| SRVC-14 | `services/assignments/` -- annotator queuing, review workflow | `annotation_assignments.py` is large (292 lines). Uses `core.features.annotation_workflow`. Has inline enrichment logic in `list_assignments`. |
| SRVC-15 | `services/vocabularies/` -- label vocabularies, merging | `vocabularies.py` includes task-vocabulary linking. Uses `core.repository.VocabularyRepo, TaskVocabularyRepo`. |
| SRVC-16 | `services/ensemble/` -- VLM pipeline, batch runs, cost reporting | `ensemble_runs.py` uses `core.features.ensemble_pipeline`. The `api/ensemble/` module (pipeline, adapters, broker, tasks) must be accessible. Taskiq task definitions must move to core per success criteria #6. |
| SRVC-17 | `services/dashboard/` -- analytics, activity feed, metrics | `dashboard.py` is simple -- delegates entirely to `core.features.dashboard`. Read-only, no sibling imports. |
| SRVC-18 | Each service has own `app.py` with standalone `FastAPI()` instance | Verified: `FastAPI()` sub-apps work standalone with `ASGITransport` in httpx 0.28.1. Each gets `GET /health`, exception handlers, and router inclusion. |
| QUAL-02 | Each service exposes `GET /health` endpoint | Add `@app.get("/health")` to each service's `app.py` returning `{"status": "ok"}`. |
</phase_requirements>

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| FastAPI | 0.128.5 | Sub-application framework | Already in use; `FastAPI()` instances work as standalone ASGI apps and as mount targets |
| Starlette | 0.52.1 | ASGI routing, Mount | Underlies FastAPI; `app.mount(path, sub_app)` for composing services into gateway |
| httpx | 0.28.1 | Testing sub-apps standalone | `ASGITransport(app=service_app)` pattern for httpx 0.28+ (no more `app=` kwarg on AsyncClient) |
| SQLAlchemy | 2.0.46 | ORM (via core layer) | Services import `core.database.get_db`, never create engines |
| Pydantic | 2.12.5 | Request/response schemas | Existing schemas in `api/schemas/` |
| taskiq | 0.12.1 | Background task broker | Ensemble pipeline tasks; broker init stays in gateway lifespan |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| slowapi | (current) | Rate limiting | Rate limiters (`limiter`, `station_limiter`, `sync_limiter`) used by auth, stations, sync, camera_modules, saved_robot_configs, invitations |
| boto3 | (current) | S3 presigning | Used directly in episodes, uploads, qc routers for presigned URLs |

## Architecture Patterns

### Recommended Service Structure
```
services/
  {name}/
    __init__.py          # Empty
    app.py               # FastAPI() instance + health + exception handlers + router inclusion
    routes.py            # APIRouter with all route handlers (thin delegators)
```

Each service's `app.py` follows this pattern:
```python
"""Auth service sub-application."""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.features.exceptions import DomainError, NotFoundError, ConflictError
from core.features.exceptions import PermissionError as DomainPermissionError
from core.features.exceptions import ValidationError as DomainValidationError

from services.auth.routes import router

app = FastAPI()


async def domain_exception_handler(request: Request, exc: DomainError):
    status_map = {
        NotFoundError: 404,
        ConflictError: 409,
        DomainPermissionError: 403,
        DomainValidationError: 422,
    }
    status_code = status_map.get(type(exc), 500)
    return JSONResponse(
        status_code=status_code,
        content={"detail": exc.message, "code": exc.code},
    )


app.add_exception_handler(DomainError, domain_exception_handler)


@app.get("/health")
async def health():
    return {"status": "ok"}


app.include_router(router)
```

### Pattern 1: Route Path Design (Mount-Aware)
**What:** Routes inside services use paths relative to the service, NOT including the full `/api/v1/{service}` prefix. The gateway mount adds the prefix.
**When to use:** Every service.
**Critical detail:** Current routers define prefixes like `prefix="/api/v1/auth"`. In the new structure, routes inside the service have NO prefix (or a minimal one). The gateway mounts at `/api/v1/auth` to preserve the original URL.

**Example:**
```python
# services/auth/routes.py
router = APIRouter(tags=["auth"])

@router.post("/login")           # NOT /api/v1/auth/login
async def login(...): ...

@router.get("/me")               # NOT /api/v1/auth/me
async def me(...): ...
```

```python
# gateway/main.py
from services.auth.app import app as auth_app
gateway.mount("/api/v1/auth", auth_app)
```

**Verified:** Tested with FastAPI 0.128.5 / Starlette 0.52.1 -- standalone access at `/login`, gateway access at `/api/v1/auth/login`. Both work correctly.

### Pattern 2: Exception Handler Isolation
**What:** Each service sub-app must register its own exception handlers. Gateway-level handlers do NOT propagate to mounted sub-apps.
**When to use:** Every service.
**Critical finding:** Tested with Starlette 0.52.1 -- when a sub-app raises an exception, only the sub-app's exception handler fires. The gateway's handler is never called for mounted sub-app routes. This means every service needs the `DomainError` handler registered in its own `app.py`.

**Mitigation:** Create a shared factory function in `core/` that registers standard exception handlers:
```python
# core/exception_handlers.py (or extend existing)
def register_domain_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_exception_handler)
    app.add_exception_handler(Exception, global_exception_handler)
```

### Pattern 3: Dependency Injection (get_db, get_current_user)
**What:** Services import `get_db` from `core.database` and auth dependencies from `core.auth_middleware`. These are standard FastAPI `Depends()` callables that work identically whether the service runs standalone or mounted.
**When to use:** Every service that needs DB access or authentication.
**Key rewiring:** Current routers import from `api.database` and `api.middleware.auth`. Services must import from `core.database` and `core.auth_middleware`.

### Pattern 4: Schema Location Strategy
**What:** During Phase 4, schemas remain in `api/schemas/` and are imported from there by services. Moving schemas per-service is deferred.
**Rationale:**
1. There are 22 schema files in `api/schemas/`. Moving them mid-extraction risks breaking other routers that haven't been extracted yet.
2. Some schemas are shared across services (e.g., `api.schemas.auth.TokenResponse` used by both `auth` and `invitations`).
3. Tests import schemas from `api/schemas/`.
4. The ROADMAP plan has 4 plans -- moving schemas per-service in the same phase would add significant complexity.

**Exception:** `sync.py` defines inline schemas (`SyncOperation`, `SyncPushRequest`, `SyncPushResponse`). These move directly into `services/sync/routes.py` (they are already local to that file).

### Pattern 5: Collections Router Special Prefix
**What:** The collections router uses `prefix="/api/v1"` instead of `prefix="/api/v1/collections"` because it has routes at multiple paths: `/collections`, `/collections/{id}`, `/my/collections`, and `/collections/{id}/operators`.
**When to use:** The collections service specifically.
**Solution:** Mount the collections sub-app at `/api/v1` with routes like `/collections`, `/collections/{id}`, `/my/collections`. Alternatively, use two mount points. This needs careful handling during gateway composition.

### Pattern 6: WebSocket Router Handling
**What:** `ws.py` defines a WebSocket endpoint at `/api/v1/ws`. It imports `async_session_factory` from `api.database` (not `get_db`). It doesn't naturally belong to any single service.
**When to use:** The stations service (since WS pushes station updates), or kept in gateway.
**Recommendation:** Include WS in the stations service since it exclusively pushes station data. Import `async_session_factory` from `core.database`.

### Pattern 7: Ensemble Taskiq Tasks in Core
**What:** Success criteria #6 requires taskiq task definitions to exist in core, not in the sub-app's lifespan. Currently, tasks are in `api/ensemble/tasks.py` and import from `api.ensemble.broker`.
**Implementation:** Move task function bodies (not the `@broker.task` decorator) to `core/features/ensemble_pipeline.py`. The actual `@broker.task` wrappers can remain in a top-level location (e.g., `worker/tasks.py` or `core/tasks.py`) since they need the broker instance. The broker initialization stays in gateway lifespan.
**Key concern from STATE.md:** "Starlette sub-application lifespan behavior is version-dependent. Spike a minimal gateway + mounted sub-app + taskiq broker before implementing the full ensemble service."

### Anti-Patterns to Avoid
- **Service importing sibling service:** `services/qc/` must NOT import from `services/episodes/`. All cross-domain access goes through `core.features.*` or `core.repository.*`.
- **Business logic in routes:** Route handlers must remain thin delegators. If a handler has more than ~10 lines of logic beyond input validation and error mapping, it belongs in `core/features/`.
- **Per-service database engines:** Services NEVER create their own SQLAlchemy engines. They use `core.database.get_db` (or `core.database.async_session_factory` for WS).
- **Per-service CORS/rate-limiting:** CORS configuration belongs at the gateway level only. Rate limiters are shared infrastructure -- services import the limiter instance, but the gateway registers the rate limit error handler.
- **Service-level lifespan:** Per STATE.md decision: "Gateway owns all lifespan -- taskiq broker starts in gateway/main.py, not in the ensemble sub-app." No service should define its own lifespan. Tested: sub-app lifespans have version-dependent behavior in Starlette.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Exception handler per service | Copy-paste handler in each app.py | Shared `register_domain_handlers(app)` factory | DRY, consistent error responses across 17 services |
| Service app factory | Manually construct each app.py differently | Template/factory pattern with consistent structure | 17 services must be structurally identical |
| Import path discovery | Manual search for api.* imports to rewire | Grep-based audit of each router's imports | Systematic, complete, no missed imports |
| Cross-service import detection | Manual review | `grep -r "from services\." services/` in verification | Catches violations automatically |

**Key insight:** The service extraction is mechanical -- every router follows the same pattern of importing from `api.*` and those imports map 1:1 to `core.*` equivalents. The risk is not in complexity but in completeness -- missing one import rewiring breaks the service.

## Common Pitfalls

### Pitfall 1: Mount Path vs Route Path Double-Prefix
**What goes wrong:** A service defines routes with the full prefix (`/api/v1/auth/login`) AND the gateway mounts at `/api/v1/auth`, resulting in the URL being `/api/v1/auth/api/v1/auth/login`.
**Why it happens:** Copy-pasting the existing router prefix into the new routes.py.
**How to avoid:** Routes in services have NO prefix (or minimal). The mount point provides the prefix. Strip `prefix="/api/v1/{service}"` from all APIRouters in services.
**Warning signs:** 404 errors when testing through gateway, but routes work standalone.

### Pitfall 2: Exception Handlers Not Registered on Sub-App
**What goes wrong:** DomainError exceptions raised in service routes return 500 Internal Server Error instead of the correct 404/409/403/422.
**Why it happens:** Assuming gateway exception handlers propagate to mounted sub-apps (they don't in Starlette 0.52.1).
**How to avoid:** Every service app.py registers domain exception handlers. Use a shared factory.
**Warning signs:** 500 errors where you expect 404/403/409.

### Pitfall 3: Rate Limiter State Not Shared
**What goes wrong:** Rate limiting doesn't work on mounted sub-apps, or `app.state.limiter` is not set.
**Why it happens:** slowapi requires `app.state.limiter = limiter` and the `RateLimitExceeded` handler on the app. Mounted sub-apps are separate `FastAPI()` instances.
**How to avoid:** Either (a) set `app.state.limiter` on each service app that uses rate limiting, or (b) defer rate limiting entirely to the gateway (Phase 5 concern). Option (b) is cleaner but means rate limits don't work in standalone testing.
**Warning signs:** Requests that should be rate-limited succeed without limit.

### Pitfall 4: api.config vs core.config Confusion
**What goes wrong:** Services import `api.config.settings` which duplicates `core.config.settings`, or import S3 helpers (`MINIO_BUCKET`, `get_s3_config`, `get_s3_presign_config`) from `api.config`.
**Why it happens:** `api.config` and `core.config` both exist and both define `Settings`. S3 config helpers are only in `api.config` (not yet in core).
**How to avoid:** Before extraction, move S3 config helpers (`get_s3_config`, `get_s3_presign_config`, `MINIO_BUCKET`) from `api/config.py` to `core/config.py` or `core/s3.py`. Then services import everything from `core.*`.
**Warning signs:** Import errors when running services standalone without `api` on PYTHONPATH.

### Pitfall 5: Schemas Still in api/schemas/
**What goes wrong:** Services import from `api.schemas.*` which requires `api` package to be importable, violating the "independently mountable" requirement.
**Why it happens:** Schemas were not moved to core or per-service during Phase 4.
**How to avoid:** Accept this as a known compromise for Phase 4. Schemas must be on PYTHONPATH alongside core. The services are "independently instantiable" (can create AsyncClient without gateway) but not "independently deployable" (still need api/schemas/ accessible). Full independence comes when schemas move per-service in a future cleanup.
**Warning signs:** ImportError for `api.schemas.*` when testing service in isolation.

### Pitfall 6: collections Router Non-Standard Prefix
**What goes wrong:** The collections router uses `prefix="/api/v1"` and has routes at `/collections`, `/my/collections`, and `/collections/{id}/operators`. Mounting at `/api/v1/collections` would break `/my/collections`.
**Why it happens:** The router was designed with a base prefix and mixed route paths.
**How to avoid:** Mount the collections service at `/api/v1` (same as its current prefix). Routes inside the service use paths like `/collections`, `/collections/{id}`, `/my/collections`. This means the collections service "owns" these paths under `/api/v1`.
**Warning signs:** 404 for `/api/v1/my/collections` after extraction.

### Pitfall 7: WebSocket async_session_factory Import
**What goes wrong:** The WS router uses `async_session_factory` directly (not `get_db` Depends) because WebSocket handlers can't use standard FastAPI dependency injection the same way.
**Why it happens:** WebSocket endpoints have different lifecycle than HTTP endpoints.
**How to avoid:** Import `async_session_factory` from `core.database` instead of `api.database`. Both modules define the same factory (core.database is the source of truth since Phase 1).
**Warning signs:** Import errors or duplicate session factories.

## Code Examples

### Service app.py Template
```python
"""Auth service sub-application."""
from fastapi import FastAPI

from core.exception_handlers import register_domain_handlers
from services.auth.routes import router

app = FastAPI()
register_domain_handlers(app)

@app.get("/health")
async def health():
    return {"status": "ok"}

app.include_router(router)
```

### Service routes.py Template (Example: dashboard)
```python
"""Dashboard service routes."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from core.auth_middleware import get_current_user
from core.models import User
from core.features.dashboard import get_activity_feed, get_admin_summary, get_dashboard_overview

router = APIRouter(tags=["dashboard"])

@router.get("/overview")
async def overview(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await get_dashboard_overview(db)

@router.get("/activity")
async def activity(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await get_activity_feed(db, limit=limit, offset=offset)

@router.get("/admin-summary")
async def admin_summary(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await get_admin_summary(db)
```

### Import Rewiring Map
```
BEFORE (api.*)                    AFTER (core.* or services.*)
─────────────────────────────     ──────────────────────────────
api.database.get_db            →  core.database.get_db
api.database.async_session_factory → core.database.async_session_factory
api.middleware.auth.*          →  core.auth_middleware.*
api.middleware.station_auth.*  →  core.station_auth.*
api.models.user.User           →  core.models.User (or core.models.user.User)
api.models.*.Model             →  core.models.* (already in core from Phase 1)
api.config.settings            →  core.config.settings
api.config.MINIO_BUCKET        →  core.config.MINIO_BUCKET (needs move)
api.config.get_s3_config       →  core.config.get_s3_config (needs move)
api.config.get_s3_presign_config → core.config.get_s3_presign_config (needs move)
api.utils.rate_limit.*         →  core.rate_limit.* (needs move or keep in api)
api.schemas.*                  →  api.schemas.* (kept in place for Phase 4)
core.features.*                →  core.features.* (already correct)
core.repository.*              →  core.repository.* (already correct)
core.state_machines.*          →  core.state_machines.* (already correct)
```

### Standalone Test Pattern (httpx 0.28+)
```python
"""Test auth service independently."""
import pytest
from httpx import ASGITransport, AsyncClient

from services.auth.app import app as auth_app

@pytest.fixture
async def client():
    transport = ASGITransport(app=auth_app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c

async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `AsyncClient(app=x)` | `AsyncClient(transport=ASGITransport(app=x))` | httpx 0.28.0 | Must use `ASGITransport` for testing sub-apps |
| Gateway exception handlers catch all | Sub-app handlers are isolated | Starlette architecture (always) | Each service needs own exception handler registration |
| Single monolithic app | `app.mount(path, sub_app)` composition | FastAPI/Starlette design pattern | Services are independent ASGI apps composed at gateway level |

**Deprecated/outdated:**
- `httpx.AsyncClient(app=...)`: Removed in httpx 0.28+. Use `ASGITransport(app=...)` instead.

## Open Questions

1. **Rate limiter sharing across mounted sub-apps**
   - What we know: slowapi requires `app.state.limiter = limiter` on the app that handles the request. Currently the monolith sets this once.
   - What's unclear: Whether setting `limiter` on the gateway propagates to mounted sub-apps, or whether each service needs its own `app.state.limiter`.
   - Recommendation: Defer rate limiting to Phase 5 (Gateway Composition). Services can import limiter decorators but the actual enforcement and error handler registration happens at the gateway level. For Phase 4, rate limit decorators stay on routes but may not fire in standalone testing.

2. **S3 config helpers location**
   - What we know: `get_s3_config()`, `get_s3_presign_config()`, and `MINIO_BUCKET` are in `api/config.py`. Services that need S3 (episodes, uploads, qc) import from there.
   - What's unclear: Whether these should move to `core/config.py` or `core/s3.py` (which already exists but only has client configuration).
   - Recommendation: Move to `core/config.py` alongside existing `Settings` class, since they are env-var-based configuration. This is a prerequisite step before extracting episodes/uploads/qc services.

3. **Ensemble module (`api/ensemble/`) relocation**
   - What we know: The ensemble module has 19 files (adapters, pipeline, broker, tasks, schemas, etc.). `core/features/ensemble_pipeline.py` already exists as the feature layer. The ensemble router imports from both `core.features.ensemble_pipeline` and `api.ensemble.adapters.registry`.
   - What's unclear: How much of `api/ensemble/` needs to move to make the ensemble service independent. The adapters/pipeline are implementation details, not service-level concerns.
   - Recommendation: Keep `api/ensemble/` in place for Phase 4 (it's implementation, not routing). Move only the taskiq task definitions out of `api/ensemble/tasks.py` into `core/tasks.py` (per success criteria #6). Full ensemble module relocation can happen in a later cleanup.

4. **`api.schemas.*` import path during Phase 4**
   - What we know: All 17 services will need schemas from `api/schemas/`. Services must be independently instantiable.
   - What's unclear: Whether "independently instantiable" means services can't import from `api.*` at all, or just can't import from `api.routers.*` or `api.main.*`.
   - Recommendation: Accept `api.schemas.*` imports as a known compromise. Success criteria #1 says "without importing the gateway or any sibling service" -- `api.schemas` is neither the gateway nor a sibling service. Add a note that schema relocation is a Phase 5/6 cleanup.

## Router-to-Service Mapping with Complexity Assessment

| Service | Source Router(s) | Lines | Complexity | Special Concerns |
|---------|-----------------|-------|------------|------------------|
| auth | auth.py | 152 | Low | Rate limiter, ValueError-to-HTTP mapping |
| users | users.py, me.py | 120 + 528 | Medium | me.py is large with shifts/assignments/QC feedback |
| invitations | invitations.py | 227 | Low | Email service, rate limiter, resend with secrets |
| stations | stations.py | 244 | Medium | Station auth middleware, rate limiters (station_limiter) |
| hardware | camera_modules.py, saved_robot_configs.py, models.py | 68 + 88 + 122 | Low | Three small routers combined, pure CRUD |
| tasks | tasks.py | 438 | High | Dataset aggregation, QC distribution, worker auth, reviewer management |
| collections | collections.py | 245 | Medium | Non-standard prefix (`/api/v1`), operator assignments |
| trials | trials.py | 92 | Low | Eval criteria import from api.schemas |
| episodes | episodes.py | 163 | Medium | S3 presigning inline, core feature delegation |
| sync | sync.py | 115 | Low | Inline schemas, station auth, sync_limiter |
| uploads | uploads.py | 209 | Medium | S3 presigning, file listing, path traversal prevention |
| qc | qc.py | 282 | High | S3 presigning, multiple repos, complex query enrichment |
| annotations | annotations.py | 181 | Low | Core feature delegation, state machine |
| assignments | annotation_assignments.py | 292 | Medium | Inline enrichment in list_assignments, multiple feature calls |
| vocabularies | vocabularies.py | 233 | Low | Task-vocabulary linking, merged labels |
| ensemble | ensemble_runs.py | 172 | Medium | Adapter registry import, taskiq task location |
| dashboard | dashboard.py | 39 | Low | Simplest service, pure delegation to core.features.dashboard |

## Prerequisite Steps (Before Service Extraction)

These must happen before or as part of the first plan:

1. **Move S3 config to core**: `MINIO_BUCKET`, `get_s3_config()`, `get_s3_presign_config()` from `api/config.py` to `core/config.py`
2. **Create shared exception handler factory**: `core/exception_handlers.py` with `register_domain_handlers(app)` function
3. **Create service scaffold**: `services/__init__.py` and the standard service directory template
4. **Move station_auth to core**: `api/middleware/station_auth.py` functions are already in `core/station_auth.py` from Phase 1 -- verify and ensure services import from `core`
5. **Move rate limit utilities**: `api/utils/rate_limit.py` needs to be accessible from services. Either move to `core/rate_limit.py` or keep in `api/utils/` as shared infrastructure.

## Sources

### Primary (HIGH confidence)
- **Codebase inspection**: All 21 router files, core layer, main.py, middleware, schemas, ensemble module -- read and analyzed directly
- **FastAPI 0.128.5 / Starlette 0.52.1 runtime tests**: Sub-app mounting, exception handler isolation, prefix routing -- tested in project's virtualenv
- **httpx 0.28.1 runtime test**: `ASGITransport` pattern verified working for sub-app standalone testing

### Secondary (MEDIUM confidence)
- **STATE.md blockers**: Starlette sub-app lifespan warning, taskiq module path concern -- documented from prior phase analysis

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- same libraries already in use, no new dependencies
- Architecture: HIGH -- patterns verified with runtime tests against project's actual package versions
- Pitfalls: HIGH -- exception handler isolation, mount prefix behavior, httpx API change all verified empirically
- Import rewiring: HIGH -- complete grep of all `api.*` imports across all 21 routers

**Research date:** 2026-02-21
**Valid until:** 2026-03-21 (stable -- no version upgrades expected during refactor)
