# Roadmap: Verlet Teleop Backend Refactor

## Overview

The refactor moves a monolithic FastAPI backend into a three-layer modular monolith: a shared Core layer (models, repositories, features, infrastructure), 17 independent Service modules (each a self-contained FastAPI sub-application), and a composing Gateway. The build order is dependency-driven and non-negotiable — Core infrastructure is established first so that every subsequent layer imports downward and never sideways. Services are extracted in batched waves. The Gateway is composed last when all service apps exist, and compatibility is verified end-to-end as a final quality gate.

## Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [x] **Phase 1: Core Infrastructure** - Establish the shared foundation all other layers import from (models, database, config, auth, S3, Alembic)
- [x] **Phase 2: Repository Layer** - Build exhaustive CRUD repositories for all 20 models so services never write inline queries
- [x] **Phase 3: Core Features** - Move existing service logic into core feature functions; place all cross-domain logic here before any service is written
- [x] **Phase 4: Service Extraction** - Extract all 17 services as independent FastAPI sub-applications in three batched waves (foundation, pipeline, analytics)
- [x] **Phase 5: Gateway Composition** - Mount all 17 service apps behind a single gateway; wire CORS, lifespan, rate limiting, and health aggregation
- [x] **Phase 6: Compatibility and Quality** - Verify all existing endpoints, tests, and architectural guardrails pass end-to-end
- [x] **Phase 7: Tech Debt Cleanup** - Close REPO-02 gap, fix core/tasks.py layering violations, harden pyproject.toml package discovery (completed 2026-02-22)

## Phase Details

### Phase 1: Core Infrastructure
**Goal**: The shared Core layer exists and is verified — all 25 SQLAlchemy model classes (across 20 model files) load through a single registry at `core.models`, the Alembic migration history points at that registry and produces an empty diff, and all shared infrastructure (database session, config, auth middleware, S3 client, state machines) is importable from `core.*`
**Depends on**: Nothing (first phase)
**Requirements**: CORE-01, CORE-02, CORE-03, CORE-04, CORE-05, CORE-06, CORE-07, COMPAT-03
**Success Criteria** (what must be TRUE):
  1. `from core.models import User, Station, Episode` (and all 25 model classes) resolves without import errors in a fresh Python process
  2. `alembic revision --autogenerate` produces an empty migration body — no tables created, altered, or dropped
  3. `len(Base.metadata.tables)` equals 25 in a test session fixture — no models are missing from the registry (NOTE: 25 tables from 20 model files; 5 files define 2 model classes each)
  4. `from core.database import get_db`, `from core.auth_middleware import get_current_user`, `from core.s3 import get_s3_client`, `from core.config import settings` all resolve without error
  5. `from core.state_machines import EpisodeState, StationState` (and all lifecycle state definitions) resolves and the state definitions match the existing application behavior
**Plans**: 4 plans

Plans:
- [x] 01-01-PLAN.md — Create core/ package skeleton, update pyproject.toml, update Alembic env.py to import from core.models
- [x] 01-02-PLAN.md — Copy all 20 model files to core/models/, write FK-ordered __init__.py registering all 25 model classes
- [x] 01-03-PLAN.md — Create core/config.py, core/database.py, core/s3.py, core/state_machines.py, core/auth_middleware.py, core/station_auth.py
- [x] 01-04-PLAN.md — Relocate Alembic migrations to core/migrations/, verify empty autogenerate diff, write verification test suite

### Phase 2: Repository Layer
**Goal**: Every model has an exhaustive CRUD repository in `core/repository/` and all direct `db.execute()` calls have been moved out of the existing routers and service files into these repositories — services will have no data access path other than the repos
**Depends on**: Phase 1
**Requirements**: REPO-01, REPO-02, REPO-03
**Success Criteria** (what must be TRUE):
  1. `from core.repository import UserRepo, StationRepo, EpisodeRepo` (and all 20 repos) resolves without error
  2. Every repository method accepts `AsyncSession` as its first parameter and never creates its own engine or session
  3. A grep of `services/` and `api/routers/` for `db.execute(` returns zero results — all DB access is via repos
  4. All 20 repository classes have test coverage for at minimum `get`, `list`, `create`, `update`, and `delete` operations using a mocked or in-memory session
**Plans**: 6 plans

Plans:
- [x] 02-01: Create core/repository/base.py with generic BaseRepository[T] class
- [x] 02-02: Write repositories for User, Invitation, PasswordReset, Station, Shift models
- [x] 02-03: Write repositories for CameraModule, SavedRobotConfig, MLModel, Task, TaskDataset, ConfigChange models
- [x] 02-04: Write repositories for Collection, CollectionOperator, Trial, Episode, Upload models
- [x] 02-05: Write repositories for QCAssignment, Annotation, AnnotationAssignment, Vocabulary, EnsembleRun models
- [x] 02-06: Audit existing routers/services and migrate all inline db.execute() calls into the appropriate repo methods

### Phase 3: Core Features
**Goal**: All existing `api/services/` business logic functions live in `core/features/`; every function that touches more than one domain model is explicitly in core, not in any individual service; service feature layers have nothing left to copy when services are written
**Depends on**: Phase 2
**Requirements**: FEAT-01, FEAT-02, FEAT-03, QUAL-03
**Success Criteria** (what must be TRUE):
  1. `from core.features.auth import hash_password, verify_password, create_access_token` resolves and the functions accept `AsyncSession` where applicable
  2. `from core.features.station_lifecycle import register_station, approve_station, process_heartbeat` resolves and the full station state machine is in core
  3. `from core.features.episode_lifecycle import create_episode, complete_episode, discard_episode` resolves and cross-domain cascade effects (e.g., collection completion) are handled in core, not deferred to services
  4. A grep of `api/services/` for business logic function definitions returns zero results — all have been moved to `core/features/`
  5. `from core.schemas import TimestampedResponse, PaginatedResponse, ErrorResponse` resolves and the base schema classes are usable by any service
**Plans**: 6 plans

Plans:
- [x] 03-01-PLAN.md — Create core/features/ package with exceptions, core/schemas/ base classes, exception handler, move auth/crypto/compatibility/config_audit
- [x] 03-02-PLAN.md — Move email_service and station_service to core/features/, update all state_machines and crypto imports
- [x] 03-03-PLAN.md — Move episode_lifecycle and qc_analysis to core/features/ (cross-domain cascades)
- [x] 03-04-PLAN.md — Move dataset_aggregation to core/features/
- [x] 03-05-PLAN.md — Extract inline router business logic into 9 new core/features/ modules
- [x] 03-06-PLAN.md — Update all router imports, slim routers, delete api/services/, final verification

### Phase 4: Service Extraction
**Goal**: All 17 services exist as independent FastAPI sub-applications under `services/`; each has its own `app.py`, `routes.py`, and `GET /health` endpoint; route handlers are thin delegators to `core.features.*`; no service imports from any sibling service; the `api/routers/` directory is deleted after all routers are migrated
**Depends on**: Phase 3
**Requirements**: SRVC-01, SRVC-02, SRVC-03, SRVC-04, SRVC-05, SRVC-06, SRVC-07, SRVC-08, SRVC-09, SRVC-10, SRVC-11, SRVC-12, SRVC-13, SRVC-14, SRVC-15, SRVC-16, SRVC-17, SRVC-18, QUAL-02
**Success Criteria** (what must be TRUE):
  1. Each of the 17 services (`services/{name}/app.py`) can be instantiated with `AsyncClient(app=service_app)` without importing the gateway or any sibling service
  2. `GET /health` returns `{"status": "ok"}` on each of the 17 service apps when run independently
  3. No route handler in any service contains a direct `db.execute()` call or inline business logic — all logic is delegated to `core.features.*`
  4. No service in `services/X/` imports from `services/Y/` — confirmed by import graph inspection
  5. The `api/routers/` directory is deleted — all routing now lives in `services/*/routes.py`
  6. The ensemble service's taskiq task definitions exist in core (not in the sub-app's lifespan)
**Plans**: 6 plans

Plans:
- [x] 04-01-PLAN.md — Create shared infrastructure (rate_limit, exception_handlers) + extract 5 foundation services (auth, users, invitations, hardware, vocabularies)
- [x] 04-02-PLAN.md — Extract 6 data pipeline services (stations, tasks, trials, episodes, sync, uploads)
- [x] 04-03-PLAN.md — Extract 6 analytics/intelligence services (collections, qc, annotations, assignments, ensemble, dashboard)
- [x] 04-04-PLAN.md — Move taskiq tasks to core, delete api/routers/, final verification
- [x] 04-05-PLAN.md — (Gap closure) Delegate inline setattr mutations to repo.update() in auth, users, hardware, trials, collections
- [x] 04-06-PLAN.md — (Gap closure) Delegate inline setattr mutations to repo.update() in stations, tasks, vocabularies, episodes + fix core/tasks.py import

### Phase 5: Gateway Composition
**Goal**: A single `gateway/main.py` mounts all 17 service sub-applications, owns the application lifespan (DB pool startup, taskiq broker startup), configures CORS and rate limiting once at the gateway level, and exposes all existing API routes under their original prefixes
**Depends on**: Phase 4
**Requirements**: GATE-01, GATE-02, GATE-03
**Success Criteria** (what must be TRUE):
  1. `uvicorn gateway.main:app` starts without error and all 17 services respond to their existing route prefixes through the gateway
  2. The taskiq broker starts during gateway lifespan and tasks submitted to `services/ensemble/` are processed — confirmed by a task executing end-to-end after gateway startup
  3. CORS headers are present on responses from any service route and are configured only in `gateway/main.py` — no service app has its own CORS middleware
  4. Rate limiting applies correctly to routes across all mounted services — a single `limiter` instance on the gateway, not per-service limiters
  5. `GET /health` on the gateway aggregates health status from all 17 mounted services
**Plans**: 2 plans

Plans:
- [x] 05-01-PLAN.md — Fix service route paths (users split, hardware rename, WS extraction, broker ref), create gateway/main.py with all router mounts, CORS, rate limiting, lifespan
- [x] 05-02-PLAN.md — Add gateway-level /health aggregation endpoint, deprecate old api/main.py entry point

### Phase 6: Compatibility and Quality
**Goal**: Every existing API endpoint returns an identical response shape to the pre-refactor monolith, every existing test passes against the gateway app, and architectural guardrails (no cross-service imports, layering enforced in CI) are verified
**Depends on**: Phase 5
**Requirements**: COMPAT-01, COMPAT-02, QUAL-01
**Success Criteria** (what must be TRUE):
  1. The full existing test suite passes with `AsyncClient(app=gateway_app)` — zero regressions introduced by the refactor
  2. Every existing API route (all 21 original router prefixes) returns a response with the same status code and response body shape as the pre-refactor monolith for representative request inputs
  3. `import-linter` configured in CI fails the build if any file in `services/X/` imports from `services/Y/` — the guardrail executes on every push
  4. A final `alembic revision --autogenerate` after all service extraction produces an empty migration — the schema is unchanged
**Plans**: 3 plans

Plans:
- [x] 06-01-PLAN.md — Migrate test suite to service-mirrored structure, rewrite imports to gateway/core, run full tests
- [x] 06-02-PLAN.md — Configure import-linter contracts (independence + layers), create alembic empty-diff CI script
- [x] 06-03-PLAN.md — (Gap closure) Create CI workflow for quality gates, verify test suite and schema stability against live PostgreSQL

### Phase 7: Tech Debt Cleanup
**Goal:** Close the remaining REPO-02 gap (1-line fix in core/tasks.py), eliminate the api.ensemble.schemas import from core, and harden pyproject.toml package discovery so all three layers install correctly without PYTHONPATH workarounds
**Depends on:** Phase 6
**Requirements:** REPO-02
**Gap Closure:** Closes gaps from v1.0 audit
**Success Criteria** (what must be TRUE):
  1. `core/tasks.py` uses `EnsembleRunRepo.create()` instead of `session.add(EnsembleRun(...))` — zero `session.add()` calls remain in `core/`
  2. `core/tasks.py` does not import from `api.ensemble.schemas` — PipelineConfig sourced from `core/` or properly typed
  3. `pyproject.toml` `packages.find.include` contains `services*` and `gateway*` — `pip install -e .` installs all three layers
  4. All 178 existing tests pass after changes

**Plans:** 1/1 plans complete

Plans:
- [ ] 07-01-PLAN.md — Replace direct ORM session calls in core/ with repository methods, consolidate pyproject.toml with package discovery and import-linter

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Core Infrastructure | 4/4 | Complete | 2026-02-21 |
| 2. Repository Layer | 6/6 | Complete | 2026-02-21 |
| 3. Core Features | 6/6 | Complete | 2026-02-22 |
| 4. Service Extraction | 6/6 | Complete | 2026-02-22 |
| 5. Gateway Composition | 2/2 | Complete | 2026-02-22 |
| 6. Compatibility and Quality | 3/3 | Complete | 2026-02-22 |
| 7. Tech Debt Cleanup | 0/1 | Complete    | 2026-02-22 |
