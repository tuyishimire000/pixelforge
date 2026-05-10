# Requirements: Verlet Teleop Backend Refactor

**Defined:** 2026-02-21
**Core Value:** Every service is independently mountable and plug-and-play — compose any product by selecting which services to mount

## v1 Requirements

Requirements for the structural refactor. Each maps to roadmap phases.

### Core Infrastructure

- [x] **CORE-01**: All 20 SQLAlchemy models centralized in `core/models/` with single `__init__.py` entry point
- [x] **CORE-02**: `core/database.py` with shared engine, session factory, and `get_db` dependency
- [x] **CORE-03**: `core/config.py` with shared `Settings` class (pydantic-settings)
- [x] **CORE-04**: `core/auth_middleware.py` with `get_current_user` and `require_role` dependencies
- [x] **CORE-05**: `core/s3.py` with shared S3/MinIO client configuration
- [x] **CORE-06**: `core/state_machines.py` with all lifecycle state definitions
- [x] **CORE-07**: `core/migrations/` with Alembic pointing to new model registry (verified empty diff)

### Repository Layer

- [x] **REPO-01**: `core/repository/base.py` with generic `BaseRepository[T]` class
- [x] **REPO-02**: One exhaustive CRUD repository per model (20 repos) in `core/repository/`
- [x] **REPO-03**: All direct `db.execute()` calls moved out of routers/services into repos

### Core Features

- [x] **FEAT-01**: Existing `api/services/` functions moved to `core/features/`
- [x] **FEAT-02**: Cross-domain business logic (cascade effects, lifecycle triggers) lives in `core/features/`, not in services
- [x] **FEAT-03**: Each core feature function accepts `AsyncSession` as parameter, returns domain objects

### Service Extraction

- [x] **SRVC-01**: `services/auth/` — login, JWT, refresh, password reset
- [x] **SRVC-02**: `services/users/` — user CRUD, roles, profile (me)
- [x] **SRVC-03**: `services/invitations/` — email invitations
- [x] **SRVC-04**: `services/stations/` — station lifecycle, heartbeats, approval
- [x] **SRVC-05**: `services/hardware/` — camera modules, robot configs, ML models
- [x] **SRVC-06**: `services/tasks/` — task definitions, config auditing
- [x] **SRVC-07**: `services/collections/` — collection lifecycle, operator assignments
- [x] **SRVC-08**: `services/trials/` — trial management
- [x] **SRVC-09**: `services/episodes/` — episode lifecycle, S3 presigning
- [x] **SRVC-10**: `services/sync/` — offline station batch sync
- [x] **SRVC-11**: `services/uploads/` — dataset uploads, state machine
- [x] **SRVC-12**: `services/qc/` — quality control, Z-score analysis
- [x] **SRVC-13**: `services/annotations/` — annotation CRUD, versioning
- [x] **SRVC-14**: `services/assignments/` — annotator queuing, review workflow
- [x] **SRVC-15**: `services/vocabularies/` — label vocabularies, merging
- [x] **SRVC-16**: `services/ensemble/` — VLM pipeline, batch runs, cost reporting
- [x] **SRVC-17**: `services/dashboard/` — analytics, activity feed, metrics
- [x] **SRVC-18**: Each service has own `app.py` with standalone `FastAPI()` instance

### Gateway

- [x] **GATE-01**: `gateway/main.py` mounts all 17 services
- [x] **GATE-02**: Gateway owns all infrastructure lifespan (DB pool, taskiq broker)
- [x] **GATE-03**: CORS, rate limiting configured at gateway level

### Compatibility

- [x] **COMPAT-01**: All existing API endpoints preserved with identical request/response shapes
- [x] **COMPAT-02**: All existing tests pass against new structure
- [x] **COMPAT-03**: Alembic migrations produce empty diff after refactor

### Quality

- [x] **QUAL-01**: `import-linter` configured in CI — fails on cross-service imports
- [x] **QUAL-02**: Each service exposes `GET /health` endpoint
- [x] **QUAL-03**: Core schema base classes: `TimestampedResponse`, `PaginatedResponse[T]`, `ErrorResponse`

## v2 Requirements

Deferred to future release. Tracked but not in current roadmap.

### Service Isolation

- **ISOL-01**: Per-service test isolation with independent conftest fixtures
- **ISOL-02**: Service-level integration tests (test each service in isolation from gateway)
- **ISOL-03**: Container/process extraction for high-load services (annotation, ensemble, data pipeline)

### Developer Experience

- **DX-01**: Service scaffolding CLI (generate new service from template)
- **DX-02**: Per-service OpenAPI docs accessible at service-level endpoints
- **DX-03**: Service dependency graph visualization

## Out of Scope

| Feature | Reason |
|---------|--------|
| Frontend refactoring | Backend-only refactor; frontend updates API imports at most |
| Dora/teleop_ipc changes | Fundamentally different purpose, untouched |
| Database-per-service | Shared PostgreSQL by design; adds complexity without benefit for single-process |
| Event bus / message queue between services | Over-engineering for in-process function calls |
| Service registry / discovery | Single-process; gateway knows all services at compile time |
| IoC container / DI framework | FastAPI `Depends()` is sufficient |
| Auto-generated CRUD routers | Exhaustive hand-written repos give full control |
| New domain features | Pure structural refactor, no behavior changes |
| Security fixes from CONCERNS.md | Separate effort |
| Performance optimizations | Separate effort |

## Traceability

Which phases cover which requirements. Updated during roadmap creation.

| Requirement | Phase | Status |
|-------------|-------|--------|
| CORE-01 | Phase 1 | Complete |
| CORE-02 | Phase 1 | Complete |
| CORE-03 | Phase 1 | Complete |
| CORE-04 | Phase 1 | Complete |
| CORE-05 | Phase 1 | Complete |
| CORE-06 | Phase 1 | Complete |
| CORE-07 | Phase 1 | Complete |
| REPO-01 | Phase 2 | Complete |
| REPO-02 | Phase 7 | Complete |
| REPO-03 | Phase 2 | Complete |
| FEAT-01 | Phase 3 | Complete |
| FEAT-02 | Phase 3 | Complete |
| FEAT-03 | Phase 3 | Complete |
| QUAL-03 | Phase 3 | Complete |
| SRVC-01 | Phase 4 | Complete |
| SRVC-02 | Phase 4 | Complete |
| SRVC-03 | Phase 4 | Complete |
| SRVC-04 | Phase 4 | Complete |
| SRVC-05 | Phase 4 | Complete |
| SRVC-06 | Phase 4 | Complete |
| SRVC-07 | Phase 4 | Complete |
| SRVC-08 | Phase 4 | Complete |
| SRVC-09 | Phase 4 | Complete |
| SRVC-10 | Phase 4 | Complete |
| SRVC-11 | Phase 4 | Complete |
| SRVC-12 | Phase 4 | Complete |
| SRVC-13 | Phase 4 | Complete |
| SRVC-14 | Phase 4 | Complete |
| SRVC-15 | Phase 4 | Complete |
| SRVC-16 | Phase 4 | Complete |
| SRVC-17 | Phase 4 | Complete |
| SRVC-18 | Phase 4 | Complete |
| QUAL-02 | Phase 4 | Complete |
| GATE-01 | Phase 5 | Complete |
| GATE-02 | Phase 5 | Complete |
| GATE-03 | Phase 5 | Complete |
| COMPAT-01 | Phase 6 | Complete |
| COMPAT-02 | Phase 6 | Complete |
| COMPAT-03 | Phase 1 | Complete |
| QUAL-01 | Phase 6 | Complete |

**Coverage:**
- v1 requirements: 40 total
- Mapped to phases: 40
- Complete: 39
- Pending (gap closure): 1 (REPO-02 → Phase 7)
- Unmapped: 0

---
*Requirements defined: 2026-02-21*
*Last updated: 2026-02-21 after roadmap creation — all requirements mapped*
