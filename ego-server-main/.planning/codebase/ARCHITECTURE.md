# Architecture

**Analysis Date:** 2026-02-22

## Pattern Overview

**Overall:** Distributed multi-tier system with a modular FastAPI gateway, a shared `core` library, isolated service modules, a real-time robot dataflow subsystem, and two frontend clients.

**Key Characteristics:**
- **Layered Core Library:** All models, repositories, schemas, and domain logic live in `teleop-manager/backend/core/`. Services import from core; core never imports from services.
- **Gateway Composition:** `teleop-manager/backend/gateway/main.py` is the single FastAPI entry point. It mounts 17+ individual service routers via `SERVICE_REGISTRY`.
- **Repository Pattern:** Every entity has a typed `BaseRepository[T]` subclass in `core/repository/`. Repositories flush only — callers own the commit.
- **Feature Layer (Domain Orchestrators):** `core/features/` contains multi-entity workflow functions (e.g. `episode_lifecycle.py`, `auth.py`, `sync.py`). These sit above repositories and below routes.
- **State Machine Enforcement:** All entity lifecycle transitions (episodes, collections, QC, annotations, uploads, assignments) are validated via `core/state_machines.py`.
- **Async-First:** All DB operations use `AsyncSession` via SQLAlchemy asyncio extension. All routes are `async def`.
- **Dual Auth:** Human users authenticate via JWT Bearer tokens. Stations authenticate via Ed25519 signature on the request body (`X-Station-Signature` header).
- **Background Tasks via Taskiq + Redis:** Ensemble VLM pipeline tasks are dispatched via `taskiq_redis.ListQueueBroker`. Task definitions live in `core/tasks.py`.

## Layers

**Gateway Layer:**
- Purpose: Compose all service routers into a single ASGI app. Manage lifespan (broker startup/shutdown), CORS, rate limiting, exception handlers, and health endpoint.
- Location: `teleop-manager/backend/gateway/main.py`
- Contains: `create_app()` factory, `SERVICE_REGISTRY`, lifespan context manager, `gateway_health()` endpoint
- Depends on: All `services/*/routes.py`, `core.exception_handlers`, `core.rate_limit`, `core.ensemble.broker`
- Used by: Uvicorn process, Taskiq worker (via `taskiq_fastapi.init`)

**Service Layer:**
- Purpose: HTTP route handlers grouped by domain. Each service is a directory under `teleop-manager/backend/services/` containing `routes.py` (and sometimes `app.py`).
- Location: `teleop-manager/backend/services/{domain}/routes.py`
- Services: `auth`, `users`, `invitations`, `hardware`, `vocabularies`, `stations`, `tasks`, `trials`, `episodes`, `sync`, `uploads`, `collections`, `qc`, `annotations`, `assignments`, `ensemble`, `dashboard`
- Depends on: `core.database`, `core.auth_middleware`, `core.schemas`, `core.features`, `core.repository`, `core.state_machines`
- Used by: Gateway (via `include_router`)

**Feature Layer (Domain Logic):**
- Purpose: Multi-step, multi-repository workflow orchestrators. Called by routes and background tasks. Handle cross-domain cascades (e.g. episode completion triggering QC creation).
- Location: `teleop-manager/backend/core/features/`
- Key modules:
  - `auth.py` — JWT creation, password hashing, registration/login/invitation workflows
  - `episode_lifecycle.py` — Episode creation, completion, discard, QC trigger, S3 metadata reads
  - `station_lifecycle.py` — TOFU registration, heartbeat processing, key rotation, event logging
  - `qc_lifecycle.py` — QC result updates, Z-score flagging, batch recheck
  - `sync.py` — Offline station sync batch: idempotent create/update episode operations
  - `ensemble_pipeline.py` — Re-exports `run_ensemble_pipeline` from `core.ensemble.pipeline`
  - `annotation_lifecycle.py` — Annotation CRUD with state machine enforcement and vocabulary merging
  - `dataset_aggregation.py` — LeRobot dataset aggregation (used by on-site worker)
  - `dashboard.py` — Cross-entity stats aggregation for overview, activity feed, admin summary
  - `compatibility.py` — Task robot_config vs station hardware_config compatibility checking
  - `exceptions.py` — Domain exception hierarchy: `DomainError`, `NotFoundError`, `ConflictError`, `PermissionError`, `ValidationError`
- Depends on: `core.repository`, `core.models`, `core.state_machines`, `core.config`
- Used by: Service routes, `core.tasks` (background tasks)

**Repository Layer:**
- Purpose: Typed async CRUD wrappers over SQLAlchemy models. `BaseRepository[T]` provides `get`, `list`, `create`, `update`, `delete`. Subclasses add domain-specific queries (e.g. `EpisodeRepo.count_by_status`, `EpisodeRepo.get_weekly_count`).
- Location: `teleop-manager/backend/core/repository/`
- Key file: `teleop-manager/backend/core/repository/base.py` (generic `BaseRepository[T]`)
- Exports: 25 repo classes via `teleop-manager/backend/core/repository/__init__.py`
- Depends on: `core.models`, SQLAlchemy `AsyncSession`
- Used by: Feature layer, service routes (direct, for simple read-only queries)

**Model Layer:**
- Purpose: SQLAlchemy ORM declarative models defining the database schema.
- Location: `teleop-manager/backend/core/models/`
- Import order: FK-dependency ordered in `teleop-manager/backend/core/models/__init__.py` to prevent mapper race conditions.
- Key models: `User`, `Session`, `Station`, `StationEvent`, `Task`, `Model`, `TaskCollection`, `Episode`, `Trial`, `DatasetUpload`, `QcResult`, `EnsembleRun`, `Annotation`, `AnnotationAssignment`, `OperatorShift`, `Vocabulary`
- Depends on: SQLAlchemy declarative base, PostgreSQL JSONB dialect
- Used by: Repository layer, alembic migrations

**Schema Layer:**
- Purpose: Pydantic v2 request/response models for API validation and serialization.
- Location: `teleop-manager/backend/core/schemas/`
- Contains: Per-entity files (`episode.py`, `station.py`, `auth.py`, etc.) + `base.py` for shared schemas
- Depends on: Pydantic v2
- Used by: Service routes, feature functions

**Ensemble Pipeline (Async VLM):**
- Purpose: Background multi-model VLM annotation pipeline. Runs concurrently against Claude, GPT-4o, and Gemini adapters, producing consensus-based episode annotations.
- Location: `teleop-manager/backend/core/ensemble/`
- Key modules:
  - `pipeline.py` — End-to-end orchestrator: proprioception -> frame sampling -> VLM (concurrent) -> embedding -> boundary detection -> consensus -> narration -> store
  - `broker.py` — Taskiq `ListQueueBroker` backed by Redis. Init'd with `taskiq_fastapi.init(broker, "gateway.main:app")`.
  - `adapters/` — Per-VLM adapters: `claude.py`, `gemini.py`, `gpt4o.py`, `base.py`, `registry.py`
  - `schemas.py` — `PipelineConfig`, `AdapterResult`, `FrameAnnotation`, `ArmConfig`
- Depends on: `core.models`, `core.database`, external VLM SDKs
- Used by: `core.tasks` (task definitions), `services/ensemble/routes.py` (trigger endpoint)

**Background Worker (On-Site Aggregation):**
- Purpose: Polls the API for queued dataset aggregation jobs and runs them on-site with LAN access to MinIO. Authenticates via `X-Worker-Secret` header.
- Location: `teleop-manager/backend/worker/main.py`
- Depends on: `core.features.dataset_aggregation`, `worker.config`, httpx
- Used by: systemd service (`worker/systemd/`)

**Dora Dataflow (Robot Control):**
- Purpose: Real-time robot teleoperation and recording. DORA-based distributed task graph connecting camera nodes, control nodes, follower/leader arm nodes, and a recorder node.
- Location: `teleop-manager/backend/dora/`
- Key components:
  - `operators/python/` — Python DORA nodes: `recorder_node.py`, `camera_node.py`, `control_node.py`, `leader_node.py`, `follower_node.py`, `lerobot_inference_node.py`
  - `operators/rust/teleop_recorder/` — High-performance Rust library for LeRobot v2.1 dataset writing (Parquet + H.264 MP4). Exposed as PyO3 module.
  - `dataflows/` — YAML dataflow definitions: `teleop_recording.yaml`, `teleop_recording_bimanual.yaml`, `teleop.yaml`, test flows
- Depends on: `teleop_ipc.ipc_protocol`, DORA framework, PyO3 Rust extension
- Used by: Station Tauri app (spawns dora runtime)

**IPC Protocol:**
- Purpose: Pydantic v2 typed schema for Unix socket messages between the Tauri station app and the DORA dataflow process.
- Location: `teleop-manager/backend/teleop_ipc/ipc_protocol.py`
- Contains: `IpcMessage` tagged union, `ErrorCode` enum, typed request/response variants, golden JSON schema file
- Used by: Station Tauri app (Rust side), DORA operators (Python side)

## Data Flow

**Episode Recording (Station → Cloud):**

1. Operator logs in via Station Tauri app → JWT acquired via `POST /api/v1/auth/login`
2. Station spawns DORA dataflow; `recorder_node.py` receives camera frames, joint states, control commands
3. Rust `teleop_recorder` library writes frames to local LeRobot v2.1 dataset (Parquet + MP4)
4. On stop: episode is finalized locally; station calls `POST /api/v1/episodes` and `POST /api/v1/dataset-uploads` to register
5. Station uploads dataset to MinIO via S3 multipart; if offline, queues in SQLite and syncs via `POST /api/v1/sync/push`
6. On upload completion: `DatasetUpload` status → `completed` → `verified`; `episode_lifecycle.ensure_qc_result()` triggers automated QC analysis

**Authentication Flow:**

1. User calls `POST /api/v1/auth/login` with email + password
2. `core.features.auth.login()` verifies bcrypt hash, checks approval status, creates access + refresh tokens
3. Subsequent requests include `Authorization: Bearer <token>`; `get_current_user` dep validates JWT and loads user from DB
4. Station requests include `X-Station-Signature` (Ed25519 signature over request body); `verify_station_signature()` checks against stored public key

**Ensemble VLM Pipeline:**

1. Manager triggers `POST /api/v1/ensemble-runs` with episode IDs
2. `services/ensemble/routes.py` calls `core.features.ensemble_pipeline.trigger_batch()`
3. `trigger_batch` creates one `EnsembleRun` per episode, dispatches `process_episode_task.kiq()` via Redis
4. Taskiq worker picks up task; `core.tasks.process_episode_task` calls `core.ensemble.pipeline.run_ensemble_pipeline()`
5. Pipeline: sample frames from S3 → query 3 VLM adapters concurrently → embed results → detect segment boundaries → compute consensus → generate narration → store draft annotation
6. `EnsembleRun.status` updated to `completed` or `failed`

**Offline Sync:**

1. Station accumulates operations in SQLite queue while disconnected
2. On reconnect: `POST /api/v1/sync/push` with `SyncPushRequest` (list of idempotent operations)
3. `core.features.sync.process_sync_batch()` applies each operation (create_episode, update_episode, create_upload), skipping duplicates via natural key check
4. Returns `{applied, skipped, errors}` counts

**State Management:**
- Entity states defined in `core/state_machines.py` as `dict[str, list[str]]` transition maps
- `validate_transition(current, target, transitions)` raises `ValueError` on invalid transitions
- Feature layer functions call `validate_transition` before applying state changes
- State machines: `EPISODE_TRANSITIONS`, `COLLECTION_TRANSITIONS`, `UPLOAD_TRANSITIONS`, `QC_TRANSITIONS`, `ANNOTATION_TRANSITIONS`, `ASSIGNMENT_TRANSITIONS`

## Key Abstractions

**BaseRepository[T]:**
- Purpose: Generic async CRUD over any SQLAlchemy model
- Examples: `teleop-manager/backend/core/repository/base.py`
- Pattern: Class-level `model` attribute; all methods are `@classmethod` receiving `db: AsyncSession` as first arg; flush only, no commit

**DomainError hierarchy:**
- Purpose: Typed exceptions that map to HTTP status codes via `domain_exception_handler`
- Examples: `teleop-manager/backend/core/features/exceptions.py`
- Pattern: `NotFoundError` → 404, `ConflictError` → 409, `PermissionError` → 403, `ValidationError` → 422

**State Machines:**
- Purpose: Enforced lifecycle transition rules for all stateful entities
- Examples: `teleop-manager/backend/core/state_machines.py`
- Pattern: Dict of `current_state -> [allowed_next_states]`; validated before DB writes in feature layer

**Service Router Module:**
- Purpose: One `APIRouter` per domain, mounted by gateway
- Examples: `teleop-manager/backend/services/episodes/routes.py`, `teleop-manager/backend/services/stations/routes.py`
- Pattern: Import from `core.*` only; never cross-import between service modules; define inline schemas only when domain-specific (e.g. sync schemas)

**VLM Adapter:**
- Purpose: Pluggable per-model VLM backend for ensemble pipeline
- Examples: `teleop-manager/backend/core/ensemble/adapters/claude.py`, `gpt4o.py`, `gemini.py`
- Pattern: All adapters extend `base.py`; registered in `registry.py`; invoked concurrently by `pipeline.py`

## Entry Points

**API Server:**
- Location: `teleop-manager/backend/gateway/main.py` — `app = create_app()`
- Triggers: Uvicorn invocation (`uvicorn gateway.main:app`)
- Responsibilities: CORS, rate limiting, exception handling, router composition, broker lifespan, health endpoint

**Taskiq Worker:**
- Location: `teleop-manager/backend/core/tasks.py` — `process_episode_task`, `process_batch_task`
- Triggers: `taskiq` CLI worker process; started separately from API
- Responsibilities: Consume Redis queue, run ensemble pipeline, update run status

**On-Site Aggregation Worker:**
- Location: `teleop-manager/backend/worker/main.py`
- Triggers: `python -m worker.main`; runs at facility with LAN MinIO access
- Responsibilities: Poll API for queued aggregation jobs, run `dataset_aggregation.run_aggregation()` locally

**DORA Dataflow:**
- Location: `teleop-manager/backend/dora/dataflows/teleop_recording.yaml` (and variants)
- Triggers: `dora start` command, invoked by Tauri station app
- Responsibilities: Real-time robot control, camera capture, episode recording to LeRobot format

**Station App:**
- Location: `teleop-manager/frontend/station/` — Tauri 2 + React 19 desktop app
- Triggers: Built binary launched by operator
- Responsibilities: Operator login, task assignment, robot control via IPC to DORA

**Manager Webapp:**
- Location: `teleop-manager/frontend/webapp/` — Bun + React 19 SPA
- Triggers: Dev server (`bun dev`) or static build served
- Responsibilities: Task creation, fleet management, QC review, dashboard, annotation

## Error Handling

**Strategy:** Domain exceptions propagate up from feature layer; gateway registers two handlers that convert them to HTTP responses.

**Patterns:**
- `DomainError` subclasses → `domain_exception_handler` → typed HTTP 404/409/403/422 with `{detail, code}` body
- Unhandled exceptions → `global_exception_handler` → HTTP 500; full detail in debug mode, sanitized in production
- Route-level: Some routes also catch `ValueError` from feature functions and re-raise as `HTTPException` for direct control over status code
- Repository: Methods return `None` when not found (not exceptions); feature layer raises `NotFoundError` after null checks

## Cross-Cutting Concerns

**Logging:** Standard `logging` module; `logging.getLogger(__name__)` per module. Heartbeat 200 responses suppressed in `uvicorn.access` log via `_HeartbeatAccessFilter`.

**Validation:** Pydantic v2 models on all route inputs. State transition validation via `core.state_machines.validate_transition`. Configuration validated via `pydantic_settings.BaseSettings`.

**Authentication:**
- Human users: `get_current_user` dependency (JWT Bearer) → `User` object; `require_role(*roles)` for RBAC
- Stations: `verify_station_signature()` (Ed25519 on body) + `require_approved_station()` for data ops
- Internal worker: `require_worker_secret` header dependency checks `WORKER_API_SECRET` env var via HMAC comparison

**Rate Limiting:** `slowapi` with three limiters: `limiter` (IP-based, general), `station_limiter` (keyed on `station_id`), `sync_limiter` (keyed on `station_id` from request state). Disabled in tests via `TELEOP_RATE_LIMIT_ENABLED=false`.

**Database Sessions:** `get_db()` async generator yields `AsyncSession`; injected via FastAPI `Depends`. Session scope = request scope. Background tasks create their own sessions via `async_session_factory`.

---

*Architecture analysis: 2026-02-22*
