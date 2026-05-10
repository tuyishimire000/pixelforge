# Domain Pitfalls: Python Monolith-to-Modular Refactoring

**Domain:** FastAPI modular monolith refactoring — core layer + pluggable services
**Researched:** 2026-02-21
**Overall confidence:** HIGH (all pitfalls derived from direct codebase analysis + established Python/SQLAlchemy/FastAPI patterns)

---

## Critical Pitfalls

Mistakes that cause rewrites, broken tests, or production regressions.

---

### Pitfall 1: Circular Imports Between Core and Services via SQLAlchemy Relationships

**What goes wrong:** SQLAlchemy `relationship()` definitions on models use string-based back-references across module boundaries. When `core/models/episode.py` declares `relationship("QcResult", back_populates="episode")` and `core/models/upload.py` also references `Episode`, Python's import system can deadlock if any service module triggers model loading before `Base` has processed all subclasses.

**Why it happens:** The current `api/models/__init__.py` uses a single import sequence where all 20 models load in one sweep, making `Base.metadata` complete before any router runs. In the new structure, `core/models/` must replicate this exact pattern — all models imported through a single `core/models/__init__.py` before any service imports them. If a service imports a model directly (`from core.models.episode import Episode`) without first importing `core.models`, and another service simultaneously imports through `core.models`, Python's module cache may catch the partial-init state of `Base`.

**Consequences:** `sqlalchemy.exc.InvalidRequestError: When initializing mapper... could not locate a polymorphic discriminant column`. Alembic autogenerate misses FKs. Tests pass individually but fail when run together.

**Prevention:**
- Maintain a single `core/models/__init__.py` that imports every model in dependency order (same as the current `api/models/__init__.py` — it already has the correct pattern).
- Services must always import models from `core.models` (the package), never from `core.models.episode` directly, to ensure `__init__.py` runs first.
- Add a `conftest.py` assertion at test session start that verifies `len(Base.metadata.tables)` equals the expected count (currently 20 tables).

**Detection:**
- `ImportError: cannot import name 'X' from partially initialized module`
- SQLAlchemy mapper initialization errors during `pytest` collection
- Missing tables in `alembic revision --autogenerate` output

**Phase:** Core layer build (Phase 1). Address the `__init__.py` structure before any service is wired.

---

### Pitfall 2: Cross-Service Business Logic Leaking Into Routes

**What goes wrong:** The current `episode_lifecycle.py` calls `sync_completed_count`, `trigger_collection_qc`, and `cascade_episode_discard` — all of which touch multiple models (`Episode`, `TaskCollection`, `QcResult`, `QcAssignment`). If these functions are split across service boundaries (e.g., `episodes` service calls into `qc` service), you get service-to-service coupling at the Python import level, not through the gateway — exactly the coupling the architecture is trying to eliminate.

**Why it happens:** Refactoring teams move functions file-by-file, following existing imports, without mapping the dependency graph first. The `sync.py` router already demonstrates this: it has an inline `from api.models.collection import TaskCollection` inside a function body (lazy import) to avoid a circular import at module load time. That's a symptom of domain coupling that will reappear during refactoring.

**Consequences:** `services/episodes/features/lifecycle.py` imports from `services/qc/` → services are no longer independently mountable. Removing the QC service from the gateway breaks the episodes service.

**Prevention:**
- Map ALL cross-domain function calls before writing any code. Specifically: `ensure_qc_result`, `cascade_episode_discard`, `sync_completed_count`, `trigger_collection_qc` are called from both `episodes.py` and `sync.py` routers. These must live in `core/features/` — not in any individual service's feature layer.
- Rule: if a function touches models owned by more than one service, it belongs in `core/features/`, not in any service.
- Enforce the rule in CI: `grep -r "from services\." services/` should return nothing.

**Detection:**
- A service `features/` file with more than one `core.repository` import for models outside its domain
- `gateway/main.py` cannot mount a service in isolation without importing another service

**Phase:** Core features design (Phase 1). The cross-service functions must be identified and placed in `core/features/` before any service receives code.

---

### Pitfall 3: Alembic Migration Source of Truth Moves

**What goes wrong:** Alembic's `env.py` points to `target_metadata = Base.metadata`. If `Base` is redefined or imported from a different path in the new `core/` package, `alembic revision --autogenerate` either generates an empty migration (if the new `Base` has no tables registered) or generates a destructive diff (if it sees a different metadata than what's in the database).

**Why it happens:** The current setup has `Base` in `api/models/__init__.py`. The new `core/models/__init__.py` will redefine `Base`. If `alembic/env.py` is not updated to import from `core.models`, autogenerate will see an empty metadata and generate DROP TABLE statements for all 20+ tables.

**Consequences:** Running `alembic upgrade head` in staging destroys all data. At minimum, a useless migration pollutes the history and must be manually deleted.

**Prevention:**
- Update `alembic/env.py`'s `target_metadata` import as the very first step, before moving any model file. Verify with `alembic revision --autogenerate -m "verify-metadata-only"` and confirm the generated file is empty (no changes detected).
- Pin this as a pass/fail gate before any PR that touches model locations.
- The Alembic `migrations/` directory should move to `core/migrations/` since core now owns all models.

**Detection:**
- Autogenerate produces a migration with `op.drop_table(...)` calls
- `alembic current` reports a different head than `alembic heads`

**Phase:** Core layer build (Phase 1), immediate first step.

---

### Pitfall 4: Breaking the `expire_on_commit=False` Assumption Across Service Boundaries

**What goes wrong:** The current `async_session_factory` sets `expire_on_commit=False`. This means ORM objects returned from a service call remain readable after the session commits. If services create their own session factories (or if the gateway mounts services that each create separate engines), objects from one service's session cannot be accessed in another service's request context.

**Why it happens:** Teams create per-service `database.py` files "to keep services independent," not realizing shared PostgreSQL means one engine and one session factory is correct and sufficient.

**Consequences:** `sqlalchemy.exc.DetachedInstanceError` when a route tries to read a relationship on an object fetched in a different session scope. These errors are intermittent (depend on whether the relationship was eager-loaded) and hard to reproduce locally.

**Prevention:**
- The single `core/database.py` owns the engine and session factory. Period. No service creates its own engine.
- Each service's `app.py` imports `get_db` from `core.database`, not from a local `database.py`.
- Verify this in CI: `grep -r "create_async_engine" services/` must return nothing.

**Detection:**
- `sqlalchemy.exc.DetachedInstanceError` appearing under load but not in tests
- Two different `engine` objects visible in profiling (different memory addresses for the same database URL)

**Phase:** Gateway composition (Phase N-1). Enforce the rule before any service app is wired into the gateway.

---

### Pitfall 5: Dashboard Service Cannot Be Independently Mounted Due to Read-Across Dependencies

**What goes wrong:** `dashboard.py` imports models from 6 domains: `Station`, `Task`, `TaskCollection`, `Episode`, `DatasetUpload`, `QcResult`, `User`. The leaderboard query joins `Episode` and `User`. The admin summary uses `ep_counts_sq` (a subquery over episodes). If `dashboard` is a service, it nominally depends on 6 other services' models.

**Why it happens:** Dashboard is fundamentally a read-across aggregation layer. It has no "owned" models of its own. The architecture says "services override/extend core" — but dashboard only reads core, it doesn't extend it.

**Consequences:** If dashboard is treated as a peer service, removing any other service from the gateway breaks the dashboard. This violates the "independently mountable" guarantee.

**Prevention:**
- Dashboard should use `core/repository/` directly for all its reads — not service feature functions. It reads from the shared database through core repos, which is always available.
- Dashboard service has zero dependencies on other *services*. It depends only on `core`.
- Document this explicitly: "Dashboard is a pure read-through aggregation service. It imports only from `core.repository`, never from other services."

**Detection:**
- `services/dashboard/features/` imports anything from `services/episodes/`, `services/qc/`, etc.
- Removing the `qc` service mount from `gateway/main.py` causes an `ImportError` in the dashboard service

**Phase:** Service boundary design (before coding services). Flag dashboard as "core-only read" in the service map.

---

### Pitfall 6: State Machine Logic Duplicated in Service Feature Layers

**What goes wrong:** `state_machines.py` currently lives in `api/services/`. It's used by `episodes.py`, `sync.py`, `collections.py`, and `uploads.py` routers. When moved to `core/state_machines.py`, each service correctly imports from core. But teams often recreate local copies of transition tables "to customize them" — e.g., `services/episodes/features/lifecycle.py` defines its own `EPISODE_TRANSITIONS` dict that diverges from core.

**Why it happens:** The override pattern ("services can extend core features") is misread as "services can redefine core data." State machine transitions are not feature logic — they are invariants. Redefining them per-service breaks consistency.

**Consequences:** A status transition valid in one service context is rejected by another service that shares the same database rows. An episode can be transitioned to `"completed"` via the episodes service but `sync.py`'s handler rejects it.

**Prevention:**
- `core/state_machines.py` is the only definition of transition tables. Mark it with a module-level comment: `# DO NOT copy or override. Services import from core.state_machines.`
- Services may add new states for their own domain-extension models, but never redefine transitions for core entities.
- Lint rule: `grep -r "EPISODE_TRANSITIONS\|COLLECTION_TRANSITIONS\|QC_TRANSITIONS" services/` must return nothing.

**Detection:**
- Two files define the same transition dict with different values
- A test passes for direct route calls but fails for sync push of the same operation

**Phase:** Core features build (Phase 1). Finalize state machines in core before service work begins.

---

## Moderate Pitfalls

---

### Pitfall 7: Premature Service Boundaries Splitting Tightly-Coupled Entities

**What goes wrong:** The planned 17 services include `trials` as a separate service. In the current codebase, `Trial` has a FK to `TaskCollection` and is queried from within `collections.py`. If `trials` and `collections` are developed as fully independent services with no shared feature functions, trial creation logic (e.g., validating against collection status) must be duplicated or must call from one service into another.

**Why it happens:** Service boundaries are drawn along model ownership, not along feature workflows. `Trial` belongs to the trials service by model ownership, but the lifecycle coupling to `Collection` is tight.

**Consequences:** Either the collections service imports from the trials service (coupling), or trial creation silently skips collection-status validation (behavior regression).

**Prevention:**
- For tightly coupled entities (Trial/Collection, QcAssignment/Episode), implement the coupling logic in `core/features/` as a shared feature, not in either service's feature layer.
- The service's own `features/` layer orchestrates core features, it doesn't implement coupling logic from scratch.
- Before writing a service, list every cross-domain validation it needs. If any cross-domain validation exists, that validation goes in core.

**Detection:**
- A service's `features/` file takes more than two repository imports as function arguments
- Existing integration tests fail when one of two coupled services is mocked out

**Phase:** Per-service implementation. Review each service's coupling list before coding that service.

---

### Pitfall 8: Alembic `env.py` `include_schemas` / Rendering Issues When Moving Models

**What goes wrong:** Models with `postgresql_where` conditions in `__table_args__` (the `Episode` partial unique index: `postgresql_where=text("status != 'discarded'")`) can be misrendered by Alembic's autogenerate if the dialect rendering context changes. Moving models to a new package path can also lose `__table_args__` if copy-paste omits them.

**Why it happens:** Refactoring is done file-by-file and `__table_args__` is at the bottom of model classes, making it easy to overlook.

**Consequences:** A migration drops and recreates an index that never needed to change, causing table locks in production. Or worse, the partial index is silently dropped, causing duplicate non-discarded episodes for the same (collection, index, station) slot.

**Prevention:**
- After moving each model to `core/models/`, run `alembic revision --autogenerate -m "post-move-{modelname}"` and verify the migration file is empty (or contains only expected changes).
- Write a test fixture that verifies `uq_episodes_collection_index_station` exists and is a partial index (`postgresql_where` clause present).

**Detection:**
- Post-move autogenerate produces a migration touching `CREATE INDEX` / `DROP INDEX` for an unchanged model
- `\d episodes` in psql shows the partial index is gone after upgrade

**Phase:** Core layer build (Phase 1), one verification step per model moved.

---

### Pitfall 9: Losing the Lazy Import Pattern in `sync.py` During Move

**What goes wrong:** `sync.py` uses a body-level `from api.models.collection import TaskCollection` inside `_handle_create_episode` to break a circular import. When this file is refactored into `services/sync/features/sync_handler.py`, the lazy import must be preserved or the circular dependency must be properly resolved by restructuring imports.

**Why it happens:** The lazy import looks like a mistake and gets "fixed" to a top-level import during refactoring, re-introducing the circular dependency.

**Consequences:** `ImportError` at process startup. The sync service fails to mount.

**Prevention:**
- Before moving any file, document every lazy/deferred import in the codebase. There is at least one: `sync.py` line 71 `from api.models.collection import TaskCollection` inside `_handle_create_episode`.
- In the new structure, this import becomes unnecessary if `core/models/__init__.py` ensures `TaskCollection` is always available at import time through the proper `core.models` import chain.
- Add a comment at the move point: "This lazy import existed to break circular dependency. Verify it is still needed in the new structure."

**Detection:**
- `ImportError` on service startup that only appears when a specific subset of services is mounted
- Test collection shows circular import tracebacks during `pytest --collect-only`

**Phase:** Service implementation for the sync service. Flag during code review.

---

### Pitfall 10: Service `app.py` Lifespan Conflicts When Mounted Into Gateway

**What goes wrong:** The current `main.py` has a `lifespan` context manager that starts and stops the taskiq broker. In the new architecture, `services/ensemble/app.py` would naturally own this lifespan. But if the ensemble service's `app.py` starts the broker in its lifespan, and `gateway/main.py` mounts the service with `app.mount("/ensemble", ensemble_app)`, the sub-application's lifespan may not fire (FastAPI sub-applications mounted via `mount()` do not execute their own `startup`/`shutdown` events in older versions of Starlette).

**Why it happens:** FastAPI/Starlette's `mount()` semantics: mounted sub-applications are ASGI apps but their `lifespan` context managers are only called if the router is not a mounted sub-app (this behavior changed across Starlette versions).

**Consequences:** The taskiq broker never starts. Ensemble pipeline calls silently enqueue tasks that are never processed.

**Prevention:**
- The gateway's `lifespan` must explicitly start all cross-service infrastructure (broker, etc.) — not delegate to service lifespans.
- Service `app.py` files should be designed for two use cases: standalone (with lifespan) and mounted (without lifespan, infrastructure provided by gateway).
- Test by running the gateway with all services mounted and verifying the broker starts exactly once.
- Reference: Starlette docs on `lifespan` vs `on_startup` for mounted apps. Verify behavior against the exact Starlette version in use (currently FastAPI 0.115.0 uses Starlette ~0.38).

**Detection:**
- `POST /ensemble_runs` returns 202 but tasks sit unprocessed in Redis
- Taskiq broker worker logs show no tasks received after gateway startup

**Phase:** Gateway composition. Build a lifespan integration test before declaring gateway complete.

---

### Pitfall 11: Rate Limiter State Lost When Services Use Different `limiter` Instances

**What goes wrong:** The current `utils/rate_limit.py` creates module-level `limiter`, `station_limiter`, and `sync_limiter` objects. These are attached to `app.state.limiter` in `main.py`. When services are split, each service's `app.py` might instantiate its own `Limiter()` object, and the rate limit state (request counters) becomes per-service rather than per-gateway.

**Why it happens:** Rate limiting utilities are copied per service for "independence," but the underlying `slowapi` limiter stores state in memory or a backend. Separate instances don't share state.

**Consequences:** A client can bypass the 200/min rate limit by hitting the same endpoint through different mounted service prefixes. Or: the gateway's `app.state.limiter` is not the limiter that sub-app routes use, causing `500 Internal Server Error` from `slowapi` middleware that can't find `limiter` on `request.app.state`.

**Prevention:**
- Rate limiters must be initialized once in `gateway/main.py` and injected into each sub-application's state at mount time.
- Pattern: after mounting each service, do `service_app.state.limiter = gateway_limiter`.
- Alternatively, move rate limiting middleware to gateway level only (request count before routing to sub-app), and remove per-route `@limiter.limit()` decorators in service routes.

**Detection:**
- `AttributeError: 'State' object has no attribute 'limiter'` in logs after mount
- Stress test shows per-service rate limits don't aggregate across the gateway

**Phase:** Gateway composition. Verify rate limiting works end-to-end with a load test before shipping.

---

## Minor Pitfalls

---

### Pitfall 12: CORS Middleware Applied Twice (Once Per Service App, Once at Gateway)

**What goes wrong:** If service `app.py` files include `CORSMiddleware` for standalone use, and the gateway also applies `CORSMiddleware`, requests receive duplicate `Access-Control-Allow-Origin` headers, causing browsers to reject responses.

**Prevention:** Service apps have no CORS middleware. Gateway owns CORS. Service `app.py` files document: "No CORS middleware here — applied by gateway."

**Phase:** Gateway composition.

---

### Pitfall 13: Pydantic Schema Naming Collisions Across Services

**What goes wrong:** Multiple services define `schemas/response.py` with class `Response`. When services are imported together in the gateway, Python's namespace does not collide (each is a separate module), but OpenAPI spec generation merges all schemas into a single JSON schema dict. Two classes named `Response` from different services may merge or overwrite each other in the OpenAPI output.

**Prevention:** Prefix all schema class names with the domain: `EpisodeResponse`, `CollectionResponse` (already done in the current codebase — maintain this convention). Never use bare generic names like `Response`, `CreateRequest`, `UpdatePayload`.

**Phase:** Per-service schema design.

---

### Pitfall 14: `taskiq` Worker Cannot Resolve Task Functions After Module Path Changes

**What goes wrong:** Taskiq serializes task functions by their Python module path (e.g., `api.ensemble.tasks.run_ensemble`). After refactoring, the path becomes `services.ensemble.features.pipeline.run_ensemble`. Any tasks already enqueued in Redis at the time of deployment use the old path and fail to deserialize.

**Prevention:** Deploy refactored code only when Redis task queues are empty. Add a pre-deployment check: `redis-cli llen <taskiq-queue-name>` must return 0. Document this in the deployment runbook.

**Phase:** Ensemble service implementation + deployment planning.

---

### Pitfall 15: `conftest.py` Fixtures That Patch `api.*` Import Paths

**What goes wrong:** The existing test suite in `backend/api/tests/` uses fixtures that patch `api.models`, `api.database`, `api.services`. After refactoring, these patches target the old path and silently do nothing, causing tests to hit real database or real S3.

**Prevention:** After each module move, audit all `unittest.mock.patch("api.*")` calls in `conftest.py` and update to the new path. Add a CI check that `grep -r "api\.models\|api\.services\|api\.database" backend/api/tests/` returns nothing (all old paths eliminated) before declaring the refactor complete.

**Phase:** Each service implementation phase — update tests immediately when moving code.

---

## Phase-Specific Warnings

| Phase Topic | Likely Pitfall | Mitigation |
|-------------|---------------|------------|
| Core layer: models | Circular imports via SQLAlchemy relationships | Single `core/models/__init__.py` with ordered imports; verify with `len(Base.metadata.tables)` |
| Core layer: Alembic | `target_metadata` pointing to old `Base` → destructive migration | Update `env.py` first; verify autogenerate produces empty migration |
| Core layer: repositories | Repositories that query across domain boundaries belong in core, not services | Map all cross-domain queries before writing repos |
| Core features | State machine transitions duplicated per service | `core/state_machines.py` is sole definition; CI grep enforcement |
| Dashboard service | Imports from other services instead of core repos | Dashboard depends only on `core.repository.*`; gateway-level validation |
| Sync service | Lazy import removed during "cleanup" | Document lazy import intent; verify circular dependency resolved properly in new structure |
| Ensemble service | Lifespan broker startup not firing when mounted | Gateway owns all lifespan; standalone vs. mounted dual-mode service design |
| Gateway composition | Per-service rate limiter instances | Single limiter initialized in gateway, propagated to sub-apps via `app.state` |
| Gateway composition | Duplicate CORS middleware | CORS only in gateway; document explicitly in service `app.py` |
| All service phases | Test patches targeting `api.*` old paths | Audit and update all `unittest.mock.patch` calls after each module move |
| Deployment | Taskiq queue tasks with old module paths | Empty task queue before deploying refactored code |

---

## Sources

- Direct codebase analysis of `teleop-manager/backend/api/` (2026-02-21): `main.py`, `models/__init__.py`, `services/episode_lifecycle.py`, `services/state_machines.py`, `routers/dashboard.py`, `routers/sync.py`, `routers/episodes.py`, `routers/collections.py`, `database.py`, `middleware/auth.py`
- Codebase concerns analysis: `.planning/codebase/CONCERNS.md`
- Project architecture analysis: `.planning/codebase/ARCHITECTURE.md`
- Project requirements: `.planning/PROJECT.md`
- FastAPI sub-application mounting behavior: FastAPI docs on `mount()` and Starlette lifespan semantics (MEDIUM confidence — behavior version-dependent; verify against Starlette 0.38 in use)
- SQLAlchemy 2.0 async session factory patterns: SQLAlchemy documentation on `async_sessionmaker` and `expire_on_commit` (HIGH confidence — standard documented behavior)
- Alembic `env.py` autogenerate mechanics: Alembic documentation on `target_metadata` (HIGH confidence — standard documented behavior)
- Taskiq task serialization by module path: taskiq documentation and source (MEDIUM confidence — verify by inspecting `taskiq` 0.12.1 serialization behavior)
