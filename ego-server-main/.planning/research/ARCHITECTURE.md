# Architecture Patterns

**Domain:** Python modular monolith with pluggable services (FastAPI + SQLAlchemy 2.0 async)
**Researched:** 2026-02-21
**Confidence:** HIGH — based on direct codebase analysis of all 21 routers, 11 services, 20 models, and supporting infrastructure. Patterns are grounded in actual code, not assumptions.

---

## Recommended Architecture

The target architecture is a three-layer modular monolith: a shared **Core** layer, 17 independent **Service** modules, and a composing **Gateway**. All layers run in a single Python process. Each layer depends only downward; no lateral imports between services.

```
gateway/
  main.py            ← mounts selected services, owns CORS/middleware/lifespan

services/
  auth/              ← each is a self-contained FastAPI sub-application
    app.py           ← FastAPI(). include_router(routes.router)
    api/routes.py    ← thin HTTP: parse request → call feature → return response
    features/        ← domain logic: calls core repos + core features ± overrides
      login.py
      token.py
    schemas/         ← service-specific Pydantic I/O models
  stations/
    app.py
    api/routes.py
    features/
      lifecycle.py   ← wraps + extends core.features.station_lifecycle
      heartbeat.py   ← wraps core.features.station_lifecycle.process_heartbeat
    schemas/
  ...

core/
  models/            ← ALL SQLAlchemy models (single source of truth)
    __init__.py      ← Base, re-exports every model
    user.py
    station.py
    episode.py
    ...              ← one file per domain entity, 20+ models
  repository/        ← exhaustive CRUD for every model
    base.py          ← generic BaseRepository[T] with get, list, create, update, delete
    user_repo.py     ← UserRepository(BaseRepository[User])
    station_repo.py  ← StationRepository: register, get_by_fingerprint, approve, rotate_key
    episode_repo.py  ← EpisodeRepository: by_collection, sync_completed_count, ...
    ...
  features/          ← default/standard business logic
    auth.py          ← hash_password, verify_password, create_access_token (from auth_service.py)
    station_lifecycle.py  ← register_station, process_heartbeat, approve_station, rotate_key
    episode_lifecycle.py  ← ensure_qc_result, cascade_episode_discard, trigger_collection_qc
    qc_analysis.py   ← run_qc_analysis, apply_zscore_flags (from services/qc_analysis.py)
    state_machines.py     ← COLLECTION_TRANSITIONS, EPISODE_TRANSITIONS, validate_transition
    email.py         ← email_service (Resend integration)
    config_audit.py  ← log_config_change
    dataset_aggregation.py  ← from services/dataset_aggregation.py
    crypto.py        ← Ed25519 verify (from services/crypto.py)
  database.py        ← engine, async_session_factory, get_db() dependency
  auth_middleware.py ← get_current_user, require_role, require_worker_secret (from middleware/auth.py)
  station_auth.py    ← verify_station_signature (from middleware/station_auth.py)
  config.py          ← Settings (pydantic-settings), get_s3_config, get_s3_presign_config
  s3.py              ← boto3 client helpers
  schemas/           ← shared base schemas (pagination, common fields)
  migrations/        ← Alembic (all models, single DB)
```

---

## Component Boundaries

| Component | Responsibility | What It Owns | What It Does NOT Own |
|-----------|---------------|--------------|----------------------|
| **Core / models** | ORM truth | All SQLAlchemy `DeclarativeBase` subclasses | No HTTP, no business logic |
| **Core / repository** | Data access | `select`, `insert`, `update`, `delete` via AsyncSession | No HTTP, no decisions about what to do with data |
| **Core / features** | Standard business logic | Domain rules (state transitions, lifecycle hooks, QC, auth) | No HTTP routing, no service-specific overrides |
| **Core / infrastructure** | Shared runtime wiring | DB engine, session factory, JWT middleware, S3 config, rate limit | No domain models |
| **Core / migrations** | Schema versioning | Alembic env.py, all version files | No runtime logic |
| **Service / api/routes** | HTTP translation | Request parsing, response serialization, dependency injection | No business logic — calls features only |
| **Service / features** | Service-specific logic | Composes, extends, or overrides core features for this domain | No direct DB access (uses repos from core) |
| **Service / schemas** | I/O contracts | Pydantic request/response models for this service | No ORM models |
| **Service / app.py** | FastAPI sub-app | Standalone `FastAPI()`, `include_router()`, lifespan if needed | No cross-service imports |
| **Gateway / main.py** | Composition | Mounts services via `app.mount()`, owns CORS, lifespan, rate limit | No business logic |

**Hard boundary rule:** Services must never import from each other. If service B needs data that service A owns, it goes through a core repository — not through service A's features or schemas. The dashboard service (which reads across all domains) is the canonical exception: it calls multiple core repos directly in its own features layer.

---

## Data Flow

### Standard Request Path (e.g., `PATCH /api/v1/stations/{id}/approve`)

```
Browser / Station App
    |
    | HTTP PATCH /api/v1/stations/{id}/approve
    v
Gateway (gateway/main.py)
    |
    | app.mount("/", stations_app)  ← routes matched by prefix
    v
Service: stations/api/routes.py
    |
    | @router.patch("/{station_id}/approve")
    | db: AsyncSession = Depends(get_db)          ← from core.database
    | _user: User = Depends(require_role("admin")) ← from core.auth_middleware
    v
Service: stations/features/lifecycle.py
    |
    | async def approve_station(db, station_id, approval_status):
    |     station = await station_repo.get(db, station_id)  ← core.repository.station_repo
    |     return await core.features.station_lifecycle.approve_station(db, station, approval_status)
    v
Core: core/features/station_lifecycle.py
    |
    | async def approve_station(db, station, approval_status):
    |     station.approval_status = approval_status
    |     db.add(StationEvent(...))
    |     await db.commit()
    v
Core: core/repository/station_repo.py
    (called for reads; lifecycle function owns the write here)
    |
    v
PostgreSQL (single shared instance)
```

**Key observations from actual code:**

1. `get_db()` in `core/database.py` yields an `AsyncSession` from `async_sessionmaker`. The same session is injected into both the auth middleware and the feature layer within a single request — they share the same transaction.

2. `require_role()` in `core/auth_middleware.py` is a closure that returns a FastAPI dependency. It calls `get_current_user()` which executes `SELECT ... FROM users WHERE id = ?` using the injected session. This pattern remains unchanged in the refactored architecture.

3. Current routers mix data access directly (`await db.execute(select(Station)...)`) with calls to service functions (`await approve_station(db, station, ...)`). The target architecture moves all `db.execute` calls into repositories, and all business logic into core features or service features.

### Request Path for Service-Overriding Core Logic

```
routes.py
    |
    v
service/features/qc_override.py
    |
    | # Override: skip z-score for this product's use case
    | async def ensure_qc_result_fast(db, episode):
    |     qc = QcResult(episode_id=episode.id, status="needs_review", ...)
    |     db.add(qc)          ← direct model use (fine; models are from core)
    |     await db.commit()
    |     # does NOT call core.features.episode_lifecycle.ensure_qc_result
```

Override means: service feature calls neither the core feature nor its repo variant; it implements its own logic using core models and repos as building blocks. This is intentional — it's the primary value of the architecture.

### WebSocket Path (ws service, unchanged from current)

```
Gateway
    |
    v
ws_service/api/routes.py  (or kept as a special-case in gateway directly)
    |
    | WebSocket("/api/v1/ws")
    | token param → core.auth_middleware.decode_access_token()
    v
ws_service/features/messaging.py
    |
    | manages connected stations dict, message dispatch
```

The WebSocket router is a special case: it's stateful and manages in-memory connection state. It should be structured as a service but may need to remain close to the gateway to manage the connection store lifetime correctly.

---

## Override and Extension Mechanism

There are four relationship patterns between a service feature and the core feature it builds on. Each has a distinct implementation shape:

### Pattern 1: Direct Use (no override needed)
Service feature calls the core feature function as-is, only handling HTTP concerns in the route.

```python
# services/stations/api/routes.py
@router.post("/register", ...)
async def register(body: StationRegister, db: AsyncSession = Depends(get_db)):
    station = await station_lifecycle.register_station(
        db,
        name=body.name,
        public_key_ed25519=body.public_key_ed25519,
        hardware_fingerprint=body.hardware_fingerprint,
        station_type=body.station_type,
    )
    return station
```

Use when: core behavior is exactly right for this service, route just shapes input/output.

### Pattern 2: Composition (wrapping core with additional steps)
Service feature calls core feature, then adds service-specific steps before or after.

```python
# services/stations/features/lifecycle.py
async def approve_and_notify(
    db: AsyncSession,
    station_id: str,
    approval_status: str,
    notifier,  # injected
) -> Station:
    # Core handles the state change
    station = await station_lifecycle.approve_station(db, station, approval_status)
    # Service adds email notification
    await notifier.send_approval_email(station)
    return station
```

Use when: core logic is correct but this service needs pre/post hooks.

### Pattern 3: Extension (subclassing or partial reuse)
Service feature reuses core's data access (repository) but replaces the business logic.

```python
# services/qc/features/review.py
async def ensure_qc_result_manual_only(db: AsyncSession, episode: Episode) -> None:
    # Reuse repo for existence check
    existing = await qc_result_repo.get_by_episode(db, episode.id)
    if existing:
        return
    # Different logic: always create "needs_review", never run auto-analysis
    qc = QcResult(episode_id=episode.id, status="needs_review", ...)
    db.add(qc)
    await db.commit()
```

Use when: core logic shares the data structures but the algorithm is different.

### Pattern 4: Full Override (replace entirely)
Service feature ignores the core feature function entirely, implements its own version.

```python
# services/auth/features/login.py  (hypothetical product with SSO)
async def login_with_sso(db: AsyncSession, sso_token: str) -> TokenResponse:
    # Does not call core.features.auth.verify_password at all
    claims = sso_provider.validate(sso_token)
    user = await user_repo.get_by_email(db, claims["email"])
    access_token = core_auth.create_access_token(user.id, user.role)
    ...
```

Use when: a different product variant needs fundamentally different behavior. Still uses core repos and core token primitives.

**The rule:** Services always use core models (no duplicate ORM classes). Services always use core repos for standard CRUD. Services may call, wrap, extend, or replace core feature functions — but they must not reach into each other's feature layers.

---

## Repository Pattern with Async SQLAlchemy 2.0

The existing codebase uses direct `await db.execute(select(Model)...)` inline in both routers and services. The target introduces an explicit repository layer. Here is how this works in practice.

### Base Repository

```python
# core/repository/base.py
from typing import Generic, TypeVar
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")

class BaseRepository(Generic[T]):
    model: type[T]

    def __init__(self, model: type[T]):
        self.model = model

    async def get(self, db: AsyncSession, id: str) -> T | None:
        result = await db.execute(select(self.model).where(self.model.id == id))
        return result.scalar_one_or_none()

    async def list(self, db: AsyncSession, *, limit: int = 100, offset: int = 0) -> list[T]:
        result = await db.execute(select(self.model).offset(offset).limit(limit))
        return list(result.scalars().all())

    async def create(self, db: AsyncSession, **kwargs) -> T:
        obj = self.model(**kwargs)
        db.add(obj)
        await db.commit()
        await db.refresh(obj)
        return obj

    async def update(self, db: AsyncSession, obj: T, **kwargs) -> T:
        for field, value in kwargs.items():
            setattr(obj, field, value)
        await db.commit()
        await db.refresh(obj)
        return obj

    async def delete(self, db: AsyncSession, obj: T) -> None:
        await db.delete(obj)
        await db.commit()
```

### Domain-Specific Repository (example)

```python
# core/repository/station_repo.py
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from core.models.station import Station, StationEvent
from core.repository.base import BaseRepository

class StationRepository(BaseRepository[Station]):
    async def get_by_fingerprint(self, db: AsyncSession, fingerprint: str) -> Station | None:
        result = await db.execute(
            select(Station).where(Station.hardware_fingerprint == fingerprint)
        )
        return result.scalar_one_or_none()

    async def list_approved(self, db: AsyncSession) -> list[Station]:
        result = await db.execute(
            select(Station).where(Station.approval_status == "approved")
        )
        return list(result.scalars().all())

    async def log_event(
        self,
        db: AsyncSession,
        station_id: str,
        event_type: str,
        payload: dict | None = None,
        operator_id: str | None = None,
    ) -> StationEvent:
        event = StationEvent(
            station_id=station_id,
            event_type=event_type,
            payload=payload,
            operator_id=operator_id,
        )
        db.add(event)
        await db.commit()
        await db.refresh(event)
        return event

station_repo = StationRepository(Station)
```

**Session management rule:** The `AsyncSession` is always injected by FastAPI's dependency system via `Depends(get_db)`. Repositories receive the session as a parameter — they do NOT create sessions themselves. This preserves transaction scope: one session per request, shared across all repo calls within that request.

**Commit discipline:** Core feature functions own `await db.commit()` calls when they complete a domain operation. Repositories that perform pure reads never commit. Routes never commit directly — they delegate to feature functions. This matches the existing pattern (e.g., `station_service.py`'s `register_station` does `db.add(); await db.commit()` — that logic moves into a core feature function and the repo provides the model object).

---

## Service Internal Structure

Each of the 17 services follows this layout:

```
services/{name}/
  __init__.py          # empty or re-exports app
  app.py               # FastAPI(title="{name}"), include_router(routes.router)
  api/
    __init__.py
    routes.py          # APIRouter, endpoint functions (thin HTTP layer)
  features/
    __init__.py
    {feature_a}.py     # one file per logical feature group
    {feature_b}.py
  schemas/
    __init__.py
    {name}.py          # Pydantic request/response models
```

### app.py Pattern

```python
# services/stations/app.py
from fastapi import FastAPI
from services.stations.api.routes import router

app = FastAPI(title="Stations Service")
app.include_router(router)
```

This makes each service independently runnable (`uvicorn services.stations.app:app`) and independently testable with an `AsyncClient` against just that sub-app.

### routes.py Pattern (thin HTTP layer)

```python
# services/stations/api/routes.py
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from core.database import get_db
from core.auth_middleware import get_current_user, require_role
from core.models.user import User
from services.stations.features import lifecycle
from services.stations.schemas.stations import StationRegisterRequest, StationResponse

router = APIRouter(prefix="/api/v1/stations", tags=["stations"])

@router.post("/register", response_model=StationResponse, status_code=201)
async def register(
    body: StationRegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    station = await lifecycle.register_station(db, body)
    return station

@router.patch("/{station_id}/approve", response_model=StationResponse)
async def approve(
    station_id: str,
    body: StationApprovalUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    return await lifecycle.approve_station(db, station_id, body.approval_status)
```

Routes do exactly three things: parse input (FastAPI + Pydantic), call one feature function, return the result. No `db.execute` directly. No business decisions.

---

## Gateway Composition

```python
# gateway/main.py
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

# Import each service's FastAPI sub-app
from services.auth.app import app as auth_app
from services.users.app import app as users_app
from services.stations.app import app as stations_app
from services.episodes.app import app as episodes_app
# ... all 17

from core.config import settings
from core.utils.error_handling import global_exception_handler
from core.utils.rate_limit import limiter


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start taskiq broker (belongs here, not in ensemble service app)
    from core.ensemble.broker import broker
    if not broker.is_worker_process:
        await broker.startup()
    yield
    if not broker.is_worker_process:
        await broker.shutdown()


def create_gateway() -> FastAPI:
    app = FastAPI(title="Teleop Manager API", version="0.1.0", lifespan=lifespan)

    app.add_exception_handler(Exception, global_exception_handler)
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Health check lives on gateway, not any service
    @app.get("/health")
    @limiter.limit("200/minute")
    async def health(request: Request):
        return {"status": "ok"}

    # Mount services — order matters for prefix overlap
    app.mount("/", auth_app)        # /api/v1/auth/*
    app.mount("/", users_app)       # /api/v1/users/*
    app.mount("/", stations_app)    # /api/v1/stations/*
    # ... remaining 14 services

    return app


app = create_gateway()
```

**Note on `app.mount()` vs `include_router()`:** The target uses sub-application mounting (`app.mount("/")`), which treats each service as a fully independent ASGI application. This enables future extraction to separate processes. `include_router()` would also work and is simpler, but couples services into the gateway's OpenAPI schema. Sub-application mounting keeps each service's schema isolated but requires an aggregated docs setup if unified docs are needed.

**Alternative — `include_router()` gateway:** If unified OpenAPI docs are a priority and process extraction is not planned, the gateway can collect routers instead of apps:

```python
from services.stations.api.routes import router as stations_router
app.include_router(stations_router)
```

This is simpler to debug, preserves a single unified `/docs`, and is appropriate if `app.mount()` complexity is not worth the isolation benefit at this stage.

---

## Anti-Patterns to Avoid

### Anti-Pattern 1: Cross-Service Imports
**What goes wrong:** `services/dashboard/features/summary.py` imports `from services/episodes/features/lifecycle import ...`
**Why bad:** Creates lateral dependency. Services can no longer be independently mounted or tested. Dashboard's existing implementation correctly avoids this by reading directly from the database (via core repos).
**Instead:** Dashboard features call core repositories directly for all reads. `episode_repo.count_by_collection(db, ...)` not `episodes_service.count_episodes(...)`.

### Anti-Pattern 2: Repository Bypassing in Routes
**What goes wrong:** `routes.py` does `await db.execute(select(Station).where(...))` directly.
**Why bad:** Data access logic scattered across HTTP layer. Cannot test feature logic without HTTP context.
**Instead:** All `db.execute` calls live in repositories. Routes only call feature functions.

### Anti-Pattern 3: Duplicate Models per Service
**What goes wrong:** `services/stations/models/station.py` defines a local `Station` class.
**Why bad:** Two sources of truth for schema, migration conflicts, relationship traversal breaks.
**Instead:** All models live exclusively in `core/models/`. Services import models from core only.

### Anti-Pattern 4: Feature Functions That Commit and Then Let the Route Also Commit
**What goes wrong:** Core feature does `await db.commit()`, route does another `await db.commit()`.
**Why bad:** Double commit is a no-op but signals confused ownership. Nested transactions become unpredictable.
**Instead:** The deepest function in the call chain that completes a domain operation owns the commit. Routes never commit; they call feature functions that commit internally. This matches the current pattern in `station_service.py`.

### Anti-Pattern 5: Services Sharing Mutable State via Module-Level Variables
**What goes wrong:** Two services both maintain module-level dicts (e.g., WebSocket connection maps) that reference the same resource.
**Why bad:** Race conditions, ordering dependencies at import time, impossible to test in isolation.
**Instead:** Any shared mutable state (WebSocket connections, in-flight task tracking) lives in the gateway's lifespan-managed context or in Redis.

### Anti-Pattern 6: God Feature Files
**What goes wrong:** `services/episodes/features/all.py` contains 600 lines covering lifecycle, QC, uploads, sync, and aggregation.
**Why bad:** Defeats the purpose of the modular structure. One file becomes a new monolith.
**Instead:** One file per logical feature group within a service. `lifecycle.py`, `presign.py`, `finalization.py` — each under 200 lines, single responsibility.

---

## Scalability Considerations

| Concern | Single process (current target) | Future: service per process |
|---------|--------------------------------|----------------------------|
| DB connections | Shared pool (pool_size=10, max_overflow=20) — fine for all 17 services | Each process needs own pool; total connections multiply |
| State machines | In-memory validate_transition() calls — stateless, fine | No change needed |
| Ensemble pipeline (Taskiq) | Broker lives in gateway lifespan — fine | Ensemble service gets its own broker if extracted |
| WebSocket state | In-memory connection map in ws service — fine for single process | Needs Redis pub/sub if extracted |
| Rate limiting | Shared SlowAPI limiter on gateway — correct | Each process needs its own limiter or shared Redis backend |
| Schema / migrations | Single Alembic env, all models registered — works | No change; migrations always run centrally |

---

## Build Order (What Must Exist Before What)

This is the critical dependency chain for the refactor. Each phase must be fully working (tests passing) before the next phase begins.

```
Phase 1: Core Infrastructure
  core/database.py      (move as-is from api/database.py)
  core/config.py        (move as-is from api/config.py)
  core/auth_middleware.py (move as-is from api/middleware/auth.py)
  core/station_auth.py  (move as-is from api/middleware/station_auth.py)
  core/models/          (move all 20 models from api/models/)
  core/migrations/      (move alembic from api/migrations/)
  REASON: Everything else imports from here. Must exist and be importable
          before any repository or feature can be written.

Phase 2: Core Repositories
  core/repository/base.py
  core/repository/{model}_repo.py  (one per model)
  REASON: Core features and service features both depend on repos.
          Repos only depend on core models, which exist after Phase 1.

Phase 3: Core Features
  core/features/auth.py            (from api/services/auth_service.py)
  core/features/state_machines.py  (from api/services/state_machines.py)
  core/features/station_lifecycle.py (from api/services/station_service.py)
  core/features/episode_lifecycle.py (from api/services/episode_lifecycle.py)
  core/features/qc_analysis.py    (from api/services/qc_analysis.py)
  core/features/email.py           (from api/services/email_service.py)
  core/features/config_audit.py    (from api/services/config_audit.py)
  core/features/dataset_aggregation.py (from api/services/dataset_aggregation.py)
  core/features/crypto.py          (from api/services/crypto.py)
  REASON: Service features call core features. Core features only depend
          on repos and models, which exist after Phase 2.

Phase 4: Service Modules (order within phase: simpler → complex)
  Simpler (no cross-service reads, no complex state):
    services/auth/    (depends: core.features.auth, user_repo, session_repo)
    services/users/   (depends: user_repo)
    services/invitations/ (depends: invitation_repo, email_repo)
    services/vocabularies/ (depends: vocabulary_repo)
    services/hardware/ (depends: camera_module_repo, robot_config_repo)
  Medium (domain state machines, S3):
    services/stations/ (depends: station_repo, core.features.station_lifecycle)
    services/tasks/    (depends: task_repo, config_audit)
    services/uploads/  (depends: upload_repo, S3)
    services/episodes/ (depends: episode_repo, core.features.episode_lifecycle, S3)
    services/trials/   (depends: trial_repo)
  Complex (cross-domain reads, ensemble, aggregation):
    services/collections/  (depends: collection_repo, episode_repo, station_repo)
    services/sync/         (depends: episode_repo, station_repo)
    services/qc/           (depends: qc_assignment_repo, episode_repo, core.features.qc_analysis)
    services/annotations/  (depends: annotation_repo, vocabulary_repo)
    services/assignments/  (depends: annotation_assignment_repo, annotation_repo)
    services/ensemble/     (depends: ensemble_run_repo, episode_repo, taskiq broker)
    services/dashboard/    (depends: all repos — reads across domains)
  REASON: Services only depend on core. Dashboard goes last because it reads
          across all repos; it can only be verified complete once all repos exist.

Phase 5: Gateway
  gateway/main.py       (mounts all 17 service apps)
  REASON: Gateway depends on all service apps existing. Goes last.
```

**Critical path:** `core/models` → `core/repository` → `core/features` → `services/*` → `gateway`

Any deviation from this order — e.g., writing a service before its core repo exists — forces the service to fall back to direct `db.execute()` in the feature layer, recreating the current problem.

---

## Current Code as Migration Source

The following existing files map directly to target locations. This is the move-not-rewrite path:

| Current location | Target location | Action |
|-----------------|----------------|--------|
| `api/models/*.py` (all 20) | `core/models/*.py` | Move, update imports |
| `api/models/__init__.py` (Base + re-exports) | `core/models/__init__.py` | Move |
| `api/database.py` | `core/database.py` | Move, update imports |
| `api/config.py` | `core/config.py` | Move, update imports |
| `api/migrations/` | `core/migrations/` | Move (Alembic env.py updates import path for Base) |
| `api/middleware/auth.py` | `core/auth_middleware.py` | Move, rename |
| `api/middleware/station_auth.py` | `core/station_auth.py` | Move, rename |
| `api/services/auth_service.py` | `core/features/auth.py` | Move, rename |
| `api/services/state_machines.py` | `core/features/state_machines.py` | Move |
| `api/services/station_service.py` | `core/features/station_lifecycle.py` | Move, rename |
| `api/services/episode_lifecycle.py` | `core/features/episode_lifecycle.py` | Move |
| `api/services/qc_analysis.py` | `core/features/qc_analysis.py` | Move |
| `api/services/email_service.py` | `core/features/email.py` | Move, rename |
| `api/services/config_audit.py` | `core/features/config_audit.py` | Move |
| `api/services/dataset_aggregation.py` | `core/features/dataset_aggregation.py` | Move |
| `api/services/crypto.py` | `core/features/crypto.py` | Move |
| `api/ensemble/` (entire subtree) | `core/ensemble/` | Move (ensemble is infrastructure) |
| `api/routers/{name}.py` | Split: `services/{name}/api/routes.py` + extract feature into `services/{name}/features/` | Refactor |
| `api/schemas/{name}.py` | `services/{name}/schemas/` | Redistribute |
| `api/main.py` | `gateway/main.py` | Rewrite (mount services instead of include_router) |

**New files with no current equivalent (must be written):**
- `core/repository/base.py` — generic BaseRepository
- `core/repository/{model}_repo.py` — one per model (20 files)
- `services/{name}/app.py` — one per service (17 files)
- `gateway/main.py` — new composition entry point

---

## Sources

- Direct analysis of `teleop-manager/backend/api/` codebase (all routers, services, models, middleware)
- `.planning/codebase/ARCHITECTURE.md` — existing architecture documentation
- `.planning/codebase/STACK.md` — confirmed SQLAlchemy 2.0.35, FastAPI 0.115.0, Python 3.11+
- `.planning/PROJECT.md` — target architecture specification
- Confidence: HIGH — all patterns derived from actual code, not inferred from documentation alone

---

*Architecture analysis: 2026-02-21*
