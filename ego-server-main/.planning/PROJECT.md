# Verlet Teleop Backend Refactor

## What This Is

A structural refactor of the verlet-teleop backend from a monolithic FastAPI application into a pluggable microservice-like architecture. The backend gets reorganized into 17 independent, mountable services sitting on top of a comprehensive core layer, all composed behind a single gateway. No new features — same behavior, better structure. Frontend, dora, and teleop_ipc are untouched.

## Core Value

Every service is independently mountable and plug-and-play — you can compose any product by selecting which services to mount in the gateway, and each service can override or extend core logic without duplicating infrastructure.

## Requirements

### Validated

<!-- Shipped and confirmed valuable. -->

- &#10003; FastAPI REST API serving all frontends and external integrations — existing
- &#10003; JWT authentication with access/refresh tokens — existing
- &#10003; Station registration, approval, heartbeat with ed25519 signatures — existing
- &#10003; Task/collection/episode lifecycle with state machines — existing
- &#10003; S3/MinIO integration for episodes, uploads, artifacts — existing
- &#10003; QC analysis with Z-score flagging — existing
- &#10003; Annotation CRUD with versioning and optimistic locking — existing
- &#10003; Annotation assignment round-robin and manager review — existing
- &#10003; VLM ensemble pipeline with batch processing — existing
- &#10003; Dataset aggregation and upload pipeline — existing
- &#10003; Dashboard analytics and activity feed — existing
- &#10003; Offline station sync — existing
- &#10003; Vocabulary/label management — existing
- &#10003; Hardware config management (cameras, robot configs, ML models) — existing
- &#10003; WebSocket real-time station communication — existing
- &#10003; Role-based authorization (admin, manager, operator) — existing
- &#10003; Alembic migrations for PostgreSQL schema — existing
- &#10003; Email invitations and password reset via Resend — existing

### Active

<!-- Current scope. Building toward these. -->

- [ ] Core layer with all SQLAlchemy models centralized
- [ ] Core layer with exhaustive CRUD repositories for every model
- [ ] Core layer with standard/default feature logic (state machines, lifecycle, auth)
- [ ] Core layer with shared infrastructure (database, S3, JWT middleware, config)
- [ ] 17 independent service modules, each with own FastAPI app
- [ ] Each service follows API → features architecture (features use/extend/override core)
- [ ] Gateway that mounts selected services into single process
- [ ] Each service independently mountable — plug and play for different products
- [ ] All existing API endpoints preserved with identical behavior
- [ ] All existing tests pass against new structure

### Out of Scope

- Frontend refactoring — backend only, frontend updates API imports if routes change
- Dora dataflows — untouched, fundamentally different purpose
- Teleop IPC — untouched, fundamentally different purpose
- New features or behavior changes — pure structural refactor
- Database schema changes — same models, same tables, same migrations
- Multi-database deployment — all services share one PostgreSQL instance
- Container/process separation — gateway mounts all services in one process (extraction is future option)
- Security fixes identified in CONCERNS.md — separate effort
- Performance optimizations — separate effort

## Context

**Current state:** Monolithic FastAPI backend with 21 routers in `backend/api/routers/`, 11 services in `backend/api/services/`, and 20 models in `backend/api/models/`. Routers mix HTTP concerns with business logic and direct database queries. Some business logic lives in services, some in routers.

**Target architecture:**

```
core/
  models/                    # ALL SQLAlchemy models
  repository/                # Exhaustive CRUD for every model
    user_repo.py             # get_by_id, get_by_email, create, update, delete, list, filter...
    station_repo.py          # Every Station CRUD operation
    episode_repo.py          # Every Episode CRUD operation
    ...                      # One repo per model, exhaustive operations
  features/                  # Standard/default business logic
    auth.py                  # Hash, verify, generate JWT
    station_lifecycle.py     # register → pending → approved
    episode_lifecycle.py     # created → recording → completed
    ...
  database.py                # Engine, session factory
  migrations/                # Alembic (shared DB)
  auth_middleware.py         # JWT verification dependency
  state_machines.py          # State definitions
  s3.py                      # S3 client config
  schemas/                   # Common base schemas

services/
  auth/                      # Login, JWT, refresh, password reset
  users/                     # User CRUD, roles, profile (me)
  invitations/               # Email invitations
  stations/                  # Station lifecycle, heartbeats, approval
  hardware/                  # Camera modules, robot configs, ML models
  tasks/                     # Task definitions, config auditing
  collections/               # Collection lifecycle, operator assignments
  trials/                    # Trial management
  episodes/                  # Episode lifecycle, S3 presigning
  sync/                      # Offline station batch sync
  uploads/                   # Dataset uploads, state machine
  qc/                        # Quality control, Z-score analysis
  annotations/               # Annotation CRUD, versioning
  assignments/               # Annotator queuing, review workflow
  vocabularies/              # Label vocabularies, merging
  ensemble/                  # VLM pipeline, batch runs, cost reporting
  dashboard/                 # Analytics, activity feed, metrics

gateway/
  main.py                    # Mount selected services
```

**Each service internally:**

```
services/{name}/
  api/routes.py              # Thin HTTP layer → feature calls
  features/
    {feature}.py             # Uses/extends/overrides core features + core repos
  schemas/
    {name}.py                # Service-specific Pydantic schemas
  app.py                     # Standalone FastAPI app
```

**Key architectural principle:** Core owns ALL data access (repositories) and default business logic (features). Services compose, extend, or override — but never duplicate CRUD. Each layer only depends downward.

**Router-to-service mapping:**

| Service | Current Routers | Models Owned |
|---------|----------------|--------------|
| auth | auth.py | (uses core User) |
| users | users.py, me.py | (uses core User) |
| invitations | invitations.py | Invitation, PasswordReset |
| stations | stations.py | Station, Shift |
| hardware | camera_modules.py, saved_robot_configs.py, models.py | CameraModule, SavedRobotConfig |
| tasks | tasks.py | Task, TaskDataset, ConfigChange |
| collections | collections.py | Collection, CollectionOperator |
| trials | trials.py | Trial |
| episodes | episodes.py | Episode |
| sync | sync.py | (uses core Episode, Station) |
| uploads | uploads.py | Upload |
| qc | qc.py | QCAssignment |
| annotations | annotations.py | Annotation |
| assignments | annotation_assignments.py | AnnotationAssignment |
| vocabularies | vocabularies.py | Vocabulary (labels) |
| ensemble | ensemble_runs.py | EnsembleRun |
| dashboard | dashboard.py | (reads across services) |

**Existing codebase map:** `.planning/codebase/` has detailed analysis of current architecture, stack, conventions, and concerns.

## Constraints

- **Backward compatibility**: All existing API endpoints must continue working with identical request/response shapes
- **Shared database**: All services share one PostgreSQL instance — no database-per-service
- **No dora/IPC changes**: `backend/dora/` and `backend/teleop_ipc/` are completely untouched
- **No frontend changes**: Frontend stays as-is; only API client imports update if route paths change
- **Python 3.11+**: Must maintain current Python version requirement
- **Existing dependencies**: Use current stack (FastAPI, SQLAlchemy 2.0, Pydantic 2.0, etc.)

## Key Decisions

<!-- Decisions that constrain future work. Add throughout project lifecycle. -->

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| 17 granular services (one per domain) | Maximum plug-and-play flexibility for composing different products | -- Pending |
| Core owns all models + exhaustive CRUD repos | Single source of truth for data access, no duplication across services | -- Pending |
| Core provides default feature logic with service-level override | Reuse standard behavior, customize only what differs per product | -- Pending |
| Shared PostgreSQL (not database-per-service) | Simplicity, existing migrations work, services already tightly coupled on data | -- Pending |
| Gateway mounts services in single process | Same deployment as today, extraction to separate processes is future option | -- Pending |
| Backend-only refactor | Minimize blast radius, frontend updates are cosmetic at most | -- Pending |

---
*Last updated: 2026-02-21 after initialization*
