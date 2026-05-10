# Feature Landscape: Modular Monolith Architecture Layer

**Domain:** Python modular monolith / pluggable service architecture
**Researched:** 2026-02-21
**Confidence:** HIGH (drawn from direct codebase analysis of the existing monolith and well-established
Python modular monolith patterns; verified against the existing test suite structure)

---

## Scope Clarification

This document covers architecture-layer features only — capabilities the refactored structure
itself must have. Domain features (auth, episodes, QC, VLM, etc.) already exist and are out of
scope here.

The question is: what does the architecture layer need so that the 17 services are genuinely
plug-and-play, developers can work on one service without breaking others, and the gateway
composes correctly?

---

## Table Stakes

Features the architecture must have. Without them, the modular structure is unusable or
collapses into the same tangle as the monolith.

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| **Centralized model registry** | All 20 SQLAlchemy models must live in one place; services import from core, never define their own | Low | Already partially done — `api/models/` contains all models. The refactor moves them to `core/models/` and ensures no service duplicates a model definition. |
| **Exhaustive CRUD repositories** | Services must never write raw SQLAlchemy queries. Every data operation goes through a repo function in core. | Medium | One `{model}_repo.py` per model (20 files). Each exposes `get_by_id`, `list`, `create`, `update`, `delete`, and domain-specific filters. Routers currently do raw `select(Station)` inline — those move to repos. |
| **Shared session dependency** | All services share one database session factory (`get_db`). Session lifecycle must not be duplicated per-service. | Low | Already in `api/database.py`. Moves to `core/database.py`. Each service's FastAPI app imports and reuses it. No per-service engine creation. |
| **Shared settings / config** | `core/config.py` owns all environment variables. Services read from core settings, never define their own `Settings` class. | Low | Already in `api/config.py`. Needs to stay one file to avoid env-var fragmentation across 17 services. |
| **Shared auth dependency** | `get_current_user` and `require_role` must be importable by any service. JWT decode logic must not be re-implemented per-service. | Low | Already in `api/middleware/auth.py`. Moves to `core/auth_middleware.py`. |
| **Service-local FastAPI app** | Each service (`services/{name}/app.py`) creates its own `FastAPI()` instance with its own router(s), independently mountable. | Low | FastAPI supports `app.mount()` for sub-applications. This is the key mechanism for plug-and-play composition. |
| **Gateway mount composition** | `gateway/main.py` creates the top-level FastAPI app and calls `app.mount("/api/v1/{prefix}", service.app)` for each selected service. | Low | The gateway is a thin composition layer — no business logic. Selecting which services to mount produces a different product variant. |
| **Strict dependency direction** | `core` never imports from `services/`. `services/{name}` never imports from `services/{other}`. Only downward deps. | Low (policy) / High (enforcement) | This is a code convention, not a runtime feature. Violated in the current monolith (routers import across domains). Must be enforced in the new structure by directory layout, import linting, or CI checks. |
| **Core default feature functions** | `core/features/` provides standard implementations of shared business logic (state machines, lifecycle transitions, auth helpers). Services call core features; they override only what differs. | Medium | Current `api/services/` contains this logic but it's not separated from service-specific code. The refactor isolates the default implementations so any service can call them without duplicating. |
| **All existing tests pass** | The test suite (`tests/conftest.py`, 20+ test files) must continue to work after the refactor. Tests use `from api.database import get_db` and `from api.main import app` — import paths change, tests must update. | Medium | Test fixture (`conftest.py`) uses `app.dependency_overrides[get_db]` to swap the DB session. This mechanism must still work after the gateway is the top-level app. |
| **Backward-compatible API routes** | All 21 existing route prefixes (`/api/v1/stations`, `/api/v1/tasks`, etc.) must be preserved identically. Route prefix is set per service in `app.py` or the router itself. | Low | FastAPI `mount()` and router `prefix` parameters handle this. No changes to route strings. |
| **Alembic migrations in core** | Schema migrations remain in `core/migrations/`. Single migration history for the shared PostgreSQL instance. Services do not own separate migration folders. | Low | Already one Alembic setup. Moves to `core/migrations/`. No structural change needed. |

---

## Differentiators

Patterns that significantly improve developer experience, debuggability, and long-term
maintainability — but the architecture works without them.

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| **Service health endpoints** | Each service `app.py` exposes `GET /health` returning `{"service": "stations", "status": "ok"}`. Gateway aggregates or exposes individual health checks. | Low | FastAPI makes this trivial. Useful for debugging which service is responsible for a route in production. |
| **Import guard / dependency linter** | A CI check (e.g., `import-linter` or a custom script) validates that no service imports from another service. Catches architectural violations before they become load-bearing. | Medium | `import-linter` is a Python library designed for exactly this. Configured via `setup.cfg` or `pyproject.toml`. Worth adding to CI from day one — violations are exponentially harder to fix later. |
| **Service-level conftest fixtures** | Pytest conftest at `services/{name}/tests/conftest.py` provides service-scoped fixtures (seed data, mocked repos). Allows each service to be tested in isolation using only core fixtures. | Medium | The current monolith has one `tests/conftest.py`. After refactoring, service-level test isolation becomes possible. Not required for the refactor itself, but enables the "independently testable" promise. |
| **Repository base class** | A `core/repository/base.py` provides `BaseRepository(model_class)` with generic `get_by_id`, `list`, `create`, `update`, `delete`. Concrete repos inherit and add model-specific queries. | Medium | Reduces boilerplate across 20 repos. Trade-off: generic base classes can obscure what a repo actually does. Only worthwhile if the 20 repos share 80%+ of the same CRUD logic (they do). |
| **Typed service context object** | A `ServiceContext` dataclass bundles `db: AsyncSession`, `current_user: User`, and `settings: Settings`. Feature functions accept context instead of positional args. Easier to extend without signature changes. | Medium | Optional pattern. Current services use positional `db` + `user` args, which works fine. Context object becomes valuable when feature functions grow to 5+ parameters. Worth adopting now since it's easier to establish a convention up front. |
| **Core schema base classes** | `core/schemas/base.py` provides `TimestampedResponse` (adds `created_at`, `updated_at`), `PaginatedResponse[T]`, and `ErrorResponse`. Service schemas inherit from core bases. | Low | Reduces schema boilerplate and enforces consistent response shapes across all 17 services. |
| **Service self-registration pattern** | Each `services/{name}/app.py` exports a `register(gateway_app: FastAPI) -> None` function that mounts itself. Gateway calls `service.register(app)` instead of manual `app.mount()`. | Low | Makes the gateway `main.py` a clean loop over a list of services rather than 17 explicit `mount()` calls. Easy to add/remove services from composition. |

---

## Anti-Features

Things to explicitly NOT build in this refactoring. Each represents an over-engineering trap
that would add complexity without benefit given the constraints (shared DB, single process,
no new features).

| Anti-Feature | Why Avoid | What to Do Instead |
|--------------|-----------|-------------------|
| **Per-service database connections** | `database-per-service` is a microservices pattern that requires distributed transactions, cross-service join workarounds, and separate migrations. The project explicitly constrains to shared PostgreSQL. | All services share the single `core/database.py` engine and session factory. |
| **Event bus / message broker between services** | Services are in the same process and share the same database. An internal event bus adds async indirection, ordering guarantees, and debugging complexity with no deployment benefit in a single-process monolith. | Services call each other's core features directly or use database queries. Taskiq already handles cross-service async work (ensemble pipeline). |
| **Service discovery / registry** | No network hops between services — they mount into one FastAPI app. A service registry would solve a problem that doesn't exist yet. | Gateway `main.py` is the registry: it's a list of services to mount. |
| **Interface / abstract base class per service** | Forcing every service to implement a formal `IService` interface adds Java-style boilerplate. Python duck typing handles this naturally. | Document the expected service module structure (app.py, routes.py, features/, schemas/). Enforce via convention and linting, not ABCs. |
| **Separate pyproject.toml per service** | Splitting Python packages means complex dependency management, import path changes, and build tooling overhead. Gains are only real when services deploy separately. | One `pyproject.toml` for the entire backend. Services are Python packages (directories with `__init__.py`), not separate pip packages. |
| **Service versioning (v1, v2 sub-routes)** | This is a pure refactor — no new features, identical behavior. Adding API versioning now introduces routing complexity for zero current benefit. | Keep existing `/api/v1/` prefixes. Address versioning if/when it becomes a product requirement. |
| **In-process service mesh (interceptors, circuit breakers)** | Services are function calls within one process. Circuit breakers are for network I/O. Wrapping inter-service calls in resilience patterns adds latency and complexity with no failure mode they actually protect against. | Handle failures where they occur: database retries, external API timeouts (S3, email, LLM). These already exist in the codebase. |
| **Auto-generated CRUD routers** | Libraries like FastCRUD or SQLModel can auto-generate CRUD endpoints from model definitions. Appealing for boilerplate reduction, but the existing codebase has significant custom logic in every router. Auto-generation would require fighting the generator to accommodate custom behavior. | Hand-write the thin router layer (routes.py). Routers are thin wrappers — the CRUD logic moves to core repos, reducing the router to 10-20 lines per endpoint. |
| **GraphQL federation layer** | Adding GraphQL as the inter-service query mechanism is a full API paradigm change, not a refactoring tool. | REST stays. Same API, reorganized source files. |

---

## Feature Dependencies

```
Centralized model registry
  → Exhaustive CRUD repositories (repos depend on models)
    → Core default feature functions (features depend on repos)
      → Service-local FastAPI app (services depend on features + repos)
        → Gateway mount composition (gateway depends on service apps)

Shared session dependency
  → All of the above (every repo and feature function takes AsyncSession)

Shared auth dependency
  → Service-local FastAPI app (routes use get_current_user / require_role)

Shared settings / config
  → Shared session dependency (database_url comes from settings)
  → Shared auth dependency (jwt_secret comes from settings)

Alembic migrations in core
  → (independent — only depends on centralized model registry for autogenerate)

All existing tests pass
  → Requires gateway to be the top-level app (conftest uses app.dependency_overrides)
  → Requires import paths to be updated (from api.* → from core.* / services.*)
```

---

## MVP Recommendation

**Phase 1: Core layer first (no services yet)**
Build `core/` with models, repos, features, database, config, auth middleware, and state machines.
Run existing tests against core imports to verify nothing broke. This is the highest-leverage
phase — every subsequent phase depends on it being correct.

**Phase 2: Services one at a time (starting with auth and users)**
Extract the simplest services first (auth, users, invitations — no complex business logic) to
validate the pattern. Then tackle the domain-heavy services (stations, episodes, qc, ensemble).

**Phase 3: Gateway composition**
Wire the gateway, verify all routes mount correctly, confirm the full test suite passes against
the composed gateway app.

**Defer:**
- Import guard linter: valuable but not blocking. Add after the refactor is complete and
  stable. Running it against a half-migrated codebase produces noise.
- Service-level test isolation: the refactor goal is to pass existing tests, not rewrite them.
  Per-service fixtures are a follow-on improvement.
- Repository base class: only introduce if repo boilerplate becomes visibly painful while
  writing 20 repos. Start with explicit per-model repos, extract a base class if the pattern
  is consistent enough to warrant it.

---

## Sources

- Direct codebase analysis: `teleop-manager/backend/api/` (2026-02-21)
  - `main.py`: existing composition pattern (21 `include_router` calls)
  - `database.py`: shared session factory (pool_size=10, max_overflow=20)
  - `middleware/auth.py`: `get_current_user`, `require_role` dependency pattern
  - `config.py`: single `Settings` class with `TELEOP_` prefix
  - `tests/conftest.py`: `app.dependency_overrides[get_db]` test fixture pattern
  - `routers/stations.py`: representative router with inline DB queries (to move to repos)
  - `services/station_service.py`: representative service (to move to core/features)
- Architecture analysis: `.planning/codebase/ARCHITECTURE.md`
- Project constraints: `.planning/PROJECT.md`
- Confidence: HIGH — all claims grounded in the actual codebase, not speculation
