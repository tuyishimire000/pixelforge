# Project Research Summary

**Project:** Verlet Teleop Backend — Modular Monolith Refactor
**Domain:** Python modular monolith / pluggable FastAPI services with shared PostgreSQL
**Researched:** 2026-02-21
**Confidence:** HIGH

## Executive Summary

This project is a structural refactor of an existing FastAPI monolith into a three-layer modular monolith: a shared **Core** layer (models, repositories, features, infrastructure), 17 independent **Service** modules (each a self-contained `FastAPI()` sub-application), and a composing **Gateway** that mounts all services via `app.mount()`. The critical insight from research is that this refactor requires zero new library additions — the entire existing stack (FastAPI 0.128.5, SQLAlchemy 2.0 async, asyncpg, pydantic-settings, taskiq) is fully sufficient. What changes is where code lives and how it composes, not what libraries it uses. The refactor is a move-and-restructure operation, not a rewrite.

The recommended approach follows a strict dependency-driven build order: Core infrastructure first (models, database, config, auth middleware), then repositories, then core feature functions, then individual services from simplest to most complex, and finally the gateway composition. This order is non-negotiable — any deviation forces services to fall back to inline database queries in the feature layer, recreating the current monolith problem. The primary value of the architecture is that each service is independently mountable and independently testable by importing only `core`, never sibling services.

The dominant risks are not technical gaps but structural discipline failures: circular SQLAlchemy model imports if `core/models/__init__.py` is not the single entry point for all models; cross-service coupling if cross-domain business logic is placed in service feature layers instead of `core/features/`; and Alembic generating destructive migrations if `env.py` is not updated as the absolute first step of Phase 1. These pitfalls are concrete, have specific detection signals, and have explicit prevention patterns — all documented in PITFALLS.md.

---

## Key Findings

### Recommended Stack

The existing stack is validated and production-confirmed from actual `.venv` dist-info files. No new top-level dependencies are required. FastAPI's `app.mount()` handles service composition natively. FastAPI `Depends()` handles dependency injection. SQLAlchemy 2.0 async session is the data access primitive. `pydantic-settings` (already a transitive dependency) manages shared configuration.

Two optional additions merit consideration: `transitions==0.9.2` for formalizing state machines (currently implemented as ad-hoc if/else guards across 5+ lifecycles), and `import-linter` for enforcing the layering rule in CI. Both are low-risk additions. All other alternatives — IoC frameworks, per-service databases, event buses, service registries, auto-generated CRUD routers — are explicitly anti-patterns for this single-process architecture.

**Core technologies:**
- **FastAPI 0.128.5 `app.mount()`**: Sub-application composition — official documented API, zero configuration overhead
- **FastAPI `Depends()`**: Dependency injection for repos, sessions, auth — already used in production; no IoC container needed
- **SQLAlchemy 2.0 async `AsyncSession`**: Single shared data access primitive — session factory in `core/database.py`, injected per-request
- **pydantic-settings 2.x**: Single `Settings` class in `core/config.py` shared by all services — already a transitive dep
- **FastAPI `lifespan`**: Gateway-owned startup/shutdown for DB pool and taskiq broker — current official API pattern
- **mypy + ruff**: Type safety and linting during refactor — catches import path mismatches and signature errors across 17 services
- **transitions 0.9.2** (optional): Formalized state machines replacing ad-hoc if/else for 5+ lifecycles
- **import-linter** (optional): CI enforcement of the layering rule (gateway → services → core)

### Expected Features

Research scope is architectural features only — domain features (auth, episodes, QC, VLM) already exist and are not in scope. The architecture layer must deliver these capabilities to make 17 services genuinely plug-and-play.

**Must have (table stakes):**
- **Centralized model registry** (`core/models/`) — all 20 SQLAlchemy models in one package with a single `__init__.py` entry point; services never define their own ORM classes
- **Exhaustive CRUD repositories** (`core/repository/`) — one `{model}_repo.py` per model; all `db.execute()` calls move out of routes and service layers into repos
- **Shared session dependency** — single `core/database.py` engine and `get_db` factory; no service creates its own engine
- **Shared settings** — single `core/config.py` `Settings` instance; no per-service env-var redefinition
- **Shared auth dependency** — `get_current_user` and `require_role` importable from `core.auth_middleware` by any service
- **Service-local FastAPI app** — each service's `app.py` creates a `FastAPI()` instance, independently mountable and independently testable
- **Gateway mount composition** — `gateway/main.py` mounts all 17 services; no business logic in the gateway
- **Strict dependency direction** — services import only from `core`, never from sibling services; enforced by layout and optionally by CI linter
- **Backward-compatible API routes** — all 21 existing route prefixes preserved identically via `APIRouter(prefix=...)` in each service
- **Alembic migrations in core** — single migration history in `core/migrations/`; no service-owned migration folders
- **All existing tests pass** — test fixtures update from `api.*` import paths to `core.*`/`services.*` paths; `app.dependency_overrides[get_db]` pattern continues to work on the gateway app

**Should have (differentiators):**
- **Repository base class** (`core/repository/base.py`) — generic `BaseRepository[T]` reduces boilerplate across 20 repos; worth introducing up front
- **Import guard in CI** — `import-linter` fails the build on any `from services.X import` within `services.Y`
- **Service health endpoints** — each service exposes `GET /health`; gateway aggregates for ops visibility
- **Core schema base classes** — `TimestampedResponse`, `PaginatedResponse[T]`, `ErrorResponse` in `core/schemas/` for consistent response shapes

**Defer:**
- **Service-level test isolation** (per-service conftest fixtures) — valuable follow-on, but the refactor goal is passing existing tests
- **Import guard linter** (if not added up front) — add after refactor stabilizes; running against a half-migrated codebase produces noise
- **Service self-registration pattern** (`register(gateway_app)`) — clean but not blocking; can be introduced as a gateway cleanup step

**Anti-features (do not build):**
- Per-service database connections
- In-process event bus between services
- Service registry / discovery
- Formal `IService` abstract base classes
- Separate `pyproject.toml` per service
- API versioning beyond existing `/api/v1/` prefix
- Auto-generated CRUD routers (FastCRUD, SQLModel)

### Architecture Approach

The target is a strict three-layer modular monolith running in a single Python process. Core is the shared foundation (no HTTP, no business logic decisions). Services are thin HTTP-to-feature translators that call core repos and core features, optionally overriding them. The gateway is a pure composition layer that mounts services and owns cross-cutting concerns (CORS, lifespan, rate limiting). Services may use core feature functions directly, compose them with additional steps, extend them by reusing repos with different logic, or fully override them — but they must never import from sibling services. Dashboard is the canonical cross-domain reader: it goes directly to `core/repository/` for all reads, skipping all service feature layers.

**Major components:**
1. **`core/models/`** — 20 SQLAlchemy ORM models, single `DeclarativeBase`, loaded via a single `__init__.py` with dependency-ordered imports
2. **`core/repository/`** — `BaseRepository[T]` + 20 domain-specific repos; session injected per-request; no self-created sessions; commits owned by feature functions
3. **`core/features/`** — Standard business logic (state machines, auth helpers, station/episode/QC lifecycles, email, crypto, ensemble); cross-domain functions live here
4. **`core/` infrastructure** — `database.py` (engine + `get_db`), `auth_middleware.py` (JWT), `station_auth.py` (Ed25519), `config.py` (Settings), `s3.py` (boto3 helpers)
5. **`services/{name}/`** — 17 service modules; each has `app.py` (`FastAPI()`), `api/routes.py` (thin HTTP), `features/` (service-specific logic), `schemas/` (Pydantic I/O)
6. **`gateway/main.py`** — Mounts all services, owns CORS, lifespan (taskiq broker, DB pool), rate limiting; no business logic

### Critical Pitfalls

1. **Circular SQLAlchemy imports via `core/models/__init__.py`** — All 20 models must load through a single `__init__.py` with dependency-ordered imports before any service triggers mapper initialization. Prevention: never import `from core.models.episode import Episode` directly; always import from `core.models` package. Detection: SQLAlchemy mapper initialization errors during pytest collection, missing tables in Alembic autogenerate.

2. **Alembic `env.py` pointing to old `Base` → destructive migrations** — If `alembic/env.py` is not updated to import `Base` from `core.models` as the very first step, autogenerate sees empty metadata and generates `DROP TABLE` statements for all 20+ tables. Prevention: update `env.py` first, then verify autogenerate produces an empty migration before moving any model.

3. **Cross-domain business logic leaked into service feature layers** — Functions that touch models across domain boundaries (e.g., `ensure_qc_result`, `cascade_episode_discard`, `sync_completed_count`) belong in `core/features/`, not in any individual service. Prevention: map all cross-domain function calls before writing any service code; CI grep that `services/` never imports from sibling `services/`.

4. **Per-service database engines breaking `expire_on_commit=False`** — Services that create their own `create_async_engine()` produce `DetachedInstanceError` under load when ORM objects cross session boundaries. Prevention: `core/database.py` is the only place the engine is created; CI grep that `services/` never calls `create_async_engine`.

5. **Gateway-mounted service lifespans not firing (taskiq broker)** — Sub-applications mounted via `app.mount()` may not execute their own `lifespan` context managers in the Starlette version in use. Prevention: gateway owns all lifespan; the taskiq broker is started in `gateway/main.py`'s lifespan context, not in the ensemble service's `app.py`. Detection: tasks enqueue but are never processed.

---

## Implications for Roadmap

Research is unusually clear on phase structure because the dependency chain is deterministic: the critical path is `core/models` → `core/repository` → `core/features` → `services/*` → `gateway`. Any deviation from this order forces services to fall back to inline database queries, recreating the problem. Research suggests five phases.

### Phase 1: Core Infrastructure

**Rationale:** Everything else imports from core. This phase must be complete and verified before any repository or service can be written. Contains the highest-risk steps (Alembic metadata, SQLAlchemy model registry).

**Delivers:** `core/database.py`, `core/config.py`, `core/auth_middleware.py`, `core/station_auth.py`, `core/models/` (all 20 models), `core/migrations/` (Alembic moved), `core/s3.py`, `core/schemas/base.py`

**Addresses (from FEATURES.md table stakes):** Centralized model registry, shared session dependency, shared settings, shared auth dependency, Alembic migrations in core

**Avoids (from PITFALLS.md):** Pitfall 1 (circular imports — single `__init__.py`), Pitfall 3 (Alembic destructive migration — `env.py` updated first), Pitfall 8 (model `__table_args__` lost during move — verify each with autogenerate)

**Gate:** `alembic revision --autogenerate` produces an empty migration. `len(Base.metadata.tables)` equals 20 in a test session fixture.

### Phase 2: Core Repositories

**Rationale:** Core features and service features both depend on repositories. Repositories only depend on models (which exist after Phase 1). Building repos before features ensures features never fall back to inline queries.

**Delivers:** `core/repository/base.py` (generic `BaseRepository[T]`), `core/repository/{model}_repo.py` for all 20 models, covering `get`, `list`, `create`, `update`, `delete` plus domain-specific filters

**Addresses (from FEATURES.md):** Exhaustive CRUD repositories, repository base class differentiator

**Avoids (from PITFALLS.md):** Pitfall 2 (cross-domain queries in repos belong in core, not services — identify them now), Pitfall 4 (no per-service engines — `AsyncSession` always injected via `Depends`)

**Gate:** All 20 repos have unit tests (with mocked session) passing.

### Phase 3: Core Features

**Rationale:** Service features call core features. Core features only depend on repos and models, both of which exist after Phase 2. State machines, lifecycles, and auth helpers must be in core before any service is written, or services will re-implement them locally.

**Delivers:** `core/features/auth.py`, `core/features/state_machines.py`, `core/features/station_lifecycle.py`, `core/features/episode_lifecycle.py`, `core/features/qc_analysis.py`, `core/features/email.py`, `core/features/config_audit.py`, `core/features/dataset_aggregation.py`, `core/features/crypto.py`

**Addresses (from FEATURES.md):** Core default feature functions, strict dependency direction

**Avoids (from PITFALLS.md):** Pitfall 6 (state machine transitions defined once in `core/state_machines.py`, never per-service), Pitfall 2 (cross-domain functions identified and placed here before service work begins)

**Gate:** Existing tests that call the moved service functions pass with updated import paths.

### Phase 4: Service Modules (simpler → complex)

**Rationale:** Services depend only on core (phases 1-3). Build simpler services first to validate the pattern (thin routes, feature delegation, no direct db.execute) before tackling domain-heavy ones. Dashboard goes last because it reads across all repos.

**Delivers:** All 17 service modules as self-contained `FastAPI()` sub-applications

**Build order within phase:**
- Simpler (no cross-service reads): `auth`, `users`, `invitations`, `vocabularies`, `hardware`
- Medium (domain state machines, S3): `stations`, `tasks`, `uploads`, `episodes`, `trials`
- Complex (cross-domain reads, ensemble, aggregation): `collections`, `sync`, `qc`, `annotations`, `assignments`, `ensemble`, `dashboard`

**Addresses (from FEATURES.md):** Service-local FastAPI app, backward-compatible API routes, all existing tests pass (import path updates)

**Avoids (from PITFALLS.md):** Pitfall 5 (dashboard uses only `core.repository.*`), Pitfall 7 (Trial/Collection coupling logic in `core/features/`, not in either service), Pitfall 9 (sync lazy import preserved or resolved cleanly), Pitfall 13 (schema class names prefixed with domain), Pitfall 15 (test patches updated per service move)

**Gate per service:** Service's test subset passes with `AsyncClient(app=service_app)` without mounting the gateway.

### Phase 5: Gateway Composition

**Rationale:** Gateway depends on all service apps existing. It is always last. This phase also wires cross-cutting concerns (CORS, lifespan, rate limiting) that must not be duplicated in service apps.

**Delivers:** `gateway/main.py` mounting all 17 services, integrated lifespan (taskiq broker, DB pool), CORS middleware, rate limiting, global exception handler, `/health` endpoint

**Addresses (from FEATURES.md):** Gateway mount composition, service health endpoints, backward-compatible API routes verified end-to-end

**Avoids (from PITFALLS.md):** Pitfall 10 (gateway owns lifespan — broker starts in gateway, not ensemble service), Pitfall 11 (single `limiter` instance on gateway, propagated to service apps via `app.state`), Pitfall 12 (CORS only in gateway — no per-service CORS middleware), Pitfall 14 (taskiq queues emptied before deployment)

**Gate:** Full test suite passes with `AsyncClient(app=gateway_app)`. Load test confirms rate limiting aggregates correctly. Taskiq broker starts and processes tasks after gateway startup.

### Phase Ordering Rationale

- **Dependency-driven:** The build order is not a convention — it is a hard technical constraint. A service that exists before its core repo does will inevitably write inline `db.execute()` calls in its feature layer.
- **Risk-front-loaded:** The two highest-risk steps (Alembic metadata migration and SQLAlchemy model registry) are in Phase 1, where they are isolated and verifiable before any service code exists.
- **Cross-domain functions resolved before service work:** All functions touching multiple domain models are placed in `core/features/` during Phase 3, before any service (Phase 4) can be written. This prevents the most common coupling error.
- **Independent service testability:** Each phase 4 service can be tested in isolation before the gateway exists. The gateway is verified last against the full suite.

### Research Flags

Phases likely needing deeper research or careful design review during planning:
- **Phase 1 (Core Models):** SQLAlchemy relationship import ordering is well-documented but failure modes are project-specific. The `core/models/__init__.py` import order must be derived from the actual FK dependency graph of the 20 models. Recommend a dedicated planning step to map model FK dependencies before writing the `__init__.py`.
- **Phase 4 (Sync service):** The existing lazy import in `sync.py` and the cross-domain coupling of `Trial`/`TaskCollection` require explicit design decisions before coding. Flag for deeper review during sync service planning.
- **Phase 4 (Ensemble service):** Taskiq broker lifespan semantics with mounted sub-applications are version-dependent (Starlette 0.38 behavior). Recommend a spike: stand up a minimal gateway that mounts a minimal sub-app with a taskiq broker lifespan and verify it fires before implementing the full ensemble service.
- **Phase 5 (Gateway):** Rate limiter propagation to sub-app state (`service_app.state.limiter = gateway_limiter`) and sub-app lifespan behavior need integration tests before the gateway is declared complete.

Phases with well-documented patterns (skip research-phase):
- **Phase 2 (Repositories):** `BaseRepository[T]` with `AsyncSession` parameter is a standard Python generics pattern. No unknowns.
- **Phase 3 (Core features):** These are existing `api/services/` files being moved and renamed. No new logic is being written. The move-not-rewrite constraint makes this low-risk.
- **Simpler Phase 4 services** (`auth`, `users`, `invitations`, `vocabularies`, `hardware`): These have minimal cross-domain coupling. Standard thin-route pattern. No research needed.

---

## Confidence Assessment

| Area | Confidence | Notes |
|------|------------|-------|
| Stack | HIGH | All versions sourced from actual `.venv` dist-info files in the project. No speculation. No new libraries needed for the core architectural patterns. |
| Features | HIGH | Derived from direct codebase analysis of all 21 routers, 11 services, 20 models, and `tests/conftest.py`. All claims are grounded in actual code, not inferred from documentation. |
| Architecture | HIGH | Three-layer modular monolith pattern is well-documented for FastAPI. Build order derived from actual FK and import dependency graph of the codebase. All component boundaries derived from existing code structure. |
| Pitfalls | HIGH (6 critical), MEDIUM (2) | Critical pitfalls are sourced from direct codebase analysis (actual lazy import in `sync.py`, actual cross-domain calls in `episode_lifecycle.py`). Two moderate-confidence items: Starlette sub-application lifespan behavior (version-dependent — verify against Starlette 0.38) and taskiq task serialization path behavior (verify against taskiq 0.12.1). |

**Overall confidence: HIGH**

### Gaps to Address

- **Starlette sub-application lifespan behavior (MEDIUM):** Whether a mounted sub-app's `lifespan` context manager fires is documented as version-dependent. The exact behavior for the installed Starlette version (implied by FastAPI 0.128.5) must be verified by a spike before implementing the ensemble service. Mitigation: gateway-owns-lifespan pattern sidesteps this regardless of Starlette behavior.
- **Taskiq task serialization module path (MEDIUM):** Taskiq 0.12.1 serializes task functions by Python module path. The exact key used (whether it uses `__module__` + `__qualname__` or a registered name) should be verified before planning the deployment step. Mitigation: empty-queue-before-deploy constraint is documented in PITFALLS.md regardless.
- **State machine implementation (MEDIUM):** The existing codebase likely implements state machine logic as ad-hoc if/else guards. The decision to introduce `transitions==0.9.2` vs. retaining plain enum + guard methods should be made during Phase 3 planning based on the actual volume and complexity of guard logic found during Phase 1-2 analysis.
- **`core/models/__init__.py` import order (project-specific):** The correct dependency-ordered import sequence for all 20 models must be derived during Phase 1 from the actual FK relationships. This is mechanical but cannot be pre-computed without the full model graph — it must be done as part of Phase 1 execution.

---

## Sources

### Primary (HIGH confidence)
- Project venv dist-info files (`.venv/lib/python3.14/site-packages/`) — all installed versions
- Direct codebase analysis of `teleop-manager/backend/api/` (2026-02-21) — all 21 routers, 11 services, 20 models, `conftest.py`, `database.py`, `middleware/auth.py`, `config.py`, `main.py`
- `.planning/codebase/ARCHITECTURE.md` — existing architecture documentation
- `.planning/PROJECT.md` — project constraints and target specification
- FastAPI official docs: sub-applications mounting — https://fastapi.tiangolo.com/advanced/sub-applications/
- FastAPI official docs: lifespan events — https://fastapi.tiangolo.com/advanced/events/
- SQLAlchemy 2.0 async docs — https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
- pydantic-settings docs — https://docs.pydantic.dev/latest/concepts/pydantic_settings/
- Alembic docs on `target_metadata` — https://alembic.sqlalchemy.org/en/latest/autogenerate.html

### Secondary (MEDIUM confidence)
- transitions library (pytransitions/transitions) — state machine pattern recommendation
- import-linter docs — https://import-linter.readthedocs.io/ — layering enforcement pattern
- Starlette lifespan semantics for mounted sub-applications — version-dependent; requires verification
- Taskiq 0.12.1 task serialization behavior — requires verification against installed version

---

*Research completed: 2026-02-21*
*Ready for roadmap: yes*
