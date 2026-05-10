# Codebase Structure

**Analysis Date:** 2026-02-22

## Directory Layout

```
verlet-teleop-mateo/               # Git root
├── .planning/                     # Project-level GSD planning docs
│   ├── codebase/                  # Codebase analysis docs (this file)
│   └── phases/                    # Phase plans for cross-repo work
├── .github/workflows/             # CI pipeline definitions
└── teleop-manager/                # Main application monorepo

teleop-manager/
├── backend/                       # Python backend (single uv project)
│   ├── core/                      # Shared library: models, repos, schemas, features
│   │   ├── models/                # SQLAlchemy ORM models (21 files)
│   │   ├── repository/            # Typed async CRUD repos (25 classes)
│   │   ├── schemas/               # Pydantic v2 request/response schemas (22 files)
│   │   ├── features/              # Domain workflow orchestrators (18 modules)
│   │   ├── ensemble/              # VLM ensemble pipeline components
│   │   │   └── adapters/          # Per-VLM adapters (claude, gpt4o, gemini)
│   │   ├── migrations/            # Alembic migration scripts
│   │   │   └── versions/          # Individual migration files (25+)
│   │   ├── config.py              # pydantic-settings app config + S3 config
│   │   ├── database.py            # Async engine, session factory, get_db()
│   │   ├── auth_middleware.py     # get_current_user, require_role, require_worker_secret
│   │   ├── station_auth.py        # verify_station_signature, require_approved_station
│   │   ├── state_machines.py      # All entity transition maps + validate_transition()
│   │   ├── exception_handlers.py  # domain_exception_handler, global_exception_handler
│   │   ├── rate_limit.py          # limiter, station_limiter, sync_limiter instances
│   │   ├── s3.py                  # get_s3_client(), get_s3_presign_client() factories
│   │   └── tasks.py               # Taskiq task definitions (process_episode_task, process_batch_task)
│   ├── gateway/                   # FastAPI entry point
│   │   └── main.py                # create_app(), SERVICE_REGISTRY, lifespan
│   ├── services/                  # Per-domain HTTP route handlers (17 directories)
│   │   ├── auth/routes.py
│   │   ├── users/routes.py
│   │   ├── invitations/routes.py
│   │   ├── hardware/routes.py
│   │   ├── vocabularies/routes.py
│   │   ├── stations/routes.py
│   │   ├── tasks/routes.py
│   │   ├── trials/routes.py
│   │   ├── episodes/routes.py
│   │   ├── sync/routes.py
│   │   ├── uploads/routes.py
│   │   ├── collections/routes.py
│   │   ├── qc/routes.py
│   │   ├── annotations/routes.py
│   │   ├── assignments/routes.py
│   │   ├── ensemble/routes.py
│   │   └── dashboard/routes.py
│   ├── worker/                    # On-site dataset aggregation worker
│   │   ├── main.py                # Poll loop, aggregation runner
│   │   ├── config.py              # API_URL, API_SECRET, POLL_INTERVAL_SECS
│   │   └── systemd/               # systemd unit files
│   ├── dora/                      # Robot control dataflow system
│   │   ├── operators/
│   │   │   ├── python/            # Python DORA node implementations
│   │   │   └── rust/teleop_recorder/  # Rust PyO3 recording library
│   │   │       └── src/           # Rust source (dataset.rs, encoder.rs, parquet_writer.rs, video_writer.rs)
│   │   ├── dataflows/             # YAML dataflow definitions
│   │   └── schemas/               # DORA-specific schemas
│   ├── teleop_ipc/                # Station↔Dora Unix socket protocol
│   │   ├── ipc_protocol.py        # Pydantic IpcMessage tagged union, ErrorCode enum
│   │   └── ipc_protocol.schema.json  # Golden JSON schema for drift checks
│   ├── tests/                     # Test suite
│   │   ├── services/              # Per-service route tests (mirrors services/ structure)
│   │   ├── integration/           # Full-workflow integration tests
│   │   └── unit/                  # Unit tests for core utilities
│   ├── scripts/                   # Admin/maintenance scripts
│   │   ├── seed/                  # Seed data files
│   │   ├── seed_test_data.py
│   │   ├── seed_aloha_towel.py
│   │   ├── backfill_uploads_qc.py
│   │   └── setup_db.sh
│   └── pyproject.toml             # uv project config, pytest settings
├── frontend/
│   ├── webapp/                    # Manager dashboard (Bun + React 19 SPA)
│   │   └── src/
│   │       ├── pages/             # Route-level page components
│   │       ├── components/        # Shared UI components
│   │       ├── hooks/             # Custom React hooks
│   │       ├── stores/            # State management
│   │       ├── lib/               # API clients, utilities
│   │       └── providers/         # React context providers
│   └── station/                   # Operator station app (Tauri 2 + React 19)
│       ├── src/                   # React frontend source
│       │   ├── components/
│       │   ├── hooks/
│       │   ├── stores/
│       │   └── lib/
│       └── src-tauri/             # Rust Tauri backend
├── annotation/                    # Annotation subsystem planning
├── docs/                          # Documentation files
├── scripts/                       # Top-level dev scripts (linux/, mac/)
├── .env.example                   # Environment variable reference
├── .env                           # Local environment (gitignored)
├── docker-compose.minio.yml       # MinIO container for local dev
├── minio-lifecycle.json           # S3 lifecycle policy for uploads bucket
└── README.md                      # Project overview and quick start
```

## Directory Purposes

**`teleop-manager/backend/core/`:**
- Purpose: Shared library imported by all services and the gateway. The single source of truth for data models, business rules, and persistence.
- Contains: ORM models, repositories, Pydantic schemas, domain feature functions, ensemble pipeline, state machines, auth middleware
- Key files: `models/__init__.py` (FK-ordered model imports), `repository/__init__.py` (25 repo exports), `state_machines.py`, `config.py`

**`teleop-manager/backend/gateway/`:**
- Purpose: FastAPI application factory. Mounts all service routers, registers global middleware and exception handlers.
- Key file: `main.py` — `SERVICE_REGISTRY`, `create_app()`, `lifespan()`

**`teleop-manager/backend/services/{domain}/`:**
- Purpose: Domain-scoped route handlers. Each directory is one logical service. Contains `routes.py` (the `APIRouter`).
- Pattern: Routes call into `core.features.*` for business logic or `core.repository.*` for simple reads. Never cross-import between services.

**`teleop-manager/backend/core/features/`:**
- Purpose: Domain workflow orchestrators. Multi-step, multi-repository functions that implement business rules.
- Key files: `auth.py`, `episode_lifecycle.py`, `station_lifecycle.py`, `qc_lifecycle.py`, `sync.py`, `ensemble_pipeline.py`, `annotation_lifecycle.py`, `dataset_aggregation.py`, `dashboard.py`, `exceptions.py`, `compatibility.py`

**`teleop-manager/backend/core/ensemble/`:**
- Purpose: VLM annotation pipeline components. Modular pipeline stages: sampling, adapter invocation, embedding, boundary detection, consensus, narration.
- Key files: `pipeline.py`, `broker.py`, `schemas.py`, `adapters/registry.py`

**`teleop-manager/backend/worker/`:**
- Purpose: Standalone process polling the API for dataset aggregation jobs and running them on-site with LAN MinIO access.
- Key files: `main.py`, `config.py`

**`teleop-manager/backend/dora/`:**
- Purpose: Real-time robot teleoperation and recording via the DORA distributed dataflow framework.
- Key files: `operators/python/recorder_node.py`, `operators/python/camera_node.py`, `operators/rust/teleop_recorder/src/`, `dataflows/teleop_recording.yaml`

**`teleop-manager/backend/teleop_ipc/`:**
- Purpose: Pydantic typed schema for Unix socket IPC between Tauri station app and DORA dataflow process.
- Key files: `ipc_protocol.py`, `ipc_protocol.schema.json`

**`teleop-manager/backend/tests/`:**
- Purpose: Pytest test suite organized to mirror the services directory structure.
- Structure: `tests/services/{domain}/` for route tests, `tests/integration/` for full-workflow tests, `tests/unit/` for isolated unit tests

**`teleop-manager/frontend/webapp/`:**
- Purpose: Bun + React 19 SPA. Manager dashboard for task management, fleet overview, QC review, annotation, and real-time monitoring.
- Key dirs: `src/pages/`, `src/components/`, `src/hooks/`, `src/stores/`, `src/lib/`

**`teleop-manager/frontend/station/`:**
- Purpose: Tauri 2 + React 19 desktop application. Operator interface for login, task picking, robot control, recording, and upload.
- Key dirs: `src/` (React), `src-tauri/` (Rust Tauri backend)

## Key File Locations

**Entry Points:**
- `teleop-manager/backend/gateway/main.py`: API server entry (`uvicorn gateway.main:app`)
- `teleop-manager/backend/worker/main.py`: On-site aggregation worker (`python -m worker.main`)
- `teleop-manager/backend/core/tasks.py`: Taskiq background task definitions

**Configuration:**
- `teleop-manager/backend/core/config.py`: App settings via `pydantic_settings` (`TELEOP_` prefix) + S3 config functions
- `teleop-manager/backend/core/database.py`: Async SQLAlchemy engine setup, `get_db()` dependency
- `teleop-manager/backend/pyproject.toml`: uv project manifest, pytest config
- `teleop-manager/.env.example`: All required environment variables with descriptions

**Core Logic:**
- `teleop-manager/backend/core/state_machines.py`: All entity lifecycle state transition maps
- `teleop-manager/backend/core/auth_middleware.py`: `get_current_user`, `require_role` FastAPI dependencies
- `teleop-manager/backend/core/station_auth.py`: Ed25519 station signature verification
- `teleop-manager/backend/core/exception_handlers.py`: Domain → HTTP status mapping
- `teleop-manager/backend/core/rate_limit.py`: `limiter`, `station_limiter`, `sync_limiter`

**Database:**
- `teleop-manager/backend/core/models/__init__.py`: Declarative base + FK-ordered model imports
- `teleop-manager/backend/core/repository/__init__.py`: All 25 repo class exports
- `teleop-manager/backend/core/repository/base.py`: `BaseRepository[T]` generic implementation
- `teleop-manager/backend/core/migrations/versions/`: Alembic migration files

**Testing:**
- `teleop-manager/backend/tests/services/`: Per-domain route tests
- `teleop-manager/backend/tests/integration/test_integration_episode_workflow.py`: End-to-end workflow test

## Naming Conventions

**Files:**
- Python backend: `snake_case.py`
- Service route files: always named `routes.py`
- Service entry files (sub-apps): `app.py`
- Repository files: named after entity (`episode.py`, `station.py`, etc.)
- Feature files: named after domain + `_lifecycle`, `_workflow`, `_analysis`, or plain domain (`auth.py`, `sync.py`)
- Migration files: `{alembic_hash}_{description}.py`

**Directories:**
- Services: lowercase domain name (`auth`, `stations`, `qc`, `ensemble`)
- `snake_case` throughout backend
- Frontend: `camelCase` component files (React convention)

**Classes:**
- Models: `PascalCase` matching entity name (`Episode`, `TaskCollection`, `QcResult`)
- Repositories: `{Entity}Repo` (`EpisodeRepo`, `StationRepo`)
- Schemas: `{Entity}Create`, `{Entity}Update`, `{Entity}Response` pattern
- Exceptions: `{Type}Error` extending `DomainError`

**Functions:**
- Feature orchestrators: verb + noun (`register_station`, `process_heartbeat`, `trigger_batch`, `ensure_qc_result`)
- Repository methods: `get`, `list`, `create`, `update`, `delete` (base) + domain-specific (`list_by_collection`, `count_completed`)
- Route handlers: verb + noun (`create_episode`, `list_stations`, `approve_station`)

## Where to Add New Code

**New API Endpoint for existing domain:**
- Add route to `teleop-manager/backend/services/{domain}/routes.py`
- Add schema to `teleop-manager/backend/core/schemas/{domain}.py`
- Add feature function to `teleop-manager/backend/core/features/{domain}_lifecycle.py` (or create new feature module)

**New Domain/Service:**
1. Create `teleop-manager/backend/services/{new_domain}/routes.py` with `APIRouter`
2. Add model to `teleop-manager/backend/core/models/{new_domain}.py` and import in `core/models/__init__.py`
3. Add repo to `teleop-manager/backend/core/repository/{new_domain}.py` and export in `core/repository/__init__.py`
4. Add schemas to `teleop-manager/backend/core/schemas/{new_domain}.py`
5. Add feature functions to `teleop-manager/backend/core/features/{new_domain}_lifecycle.py`
6. Register router in `teleop-manager/backend/gateway/main.py` `SERVICE_REGISTRY`
7. Add tests to `teleop-manager/backend/tests/services/{new_domain}/`

**New ORM Model:**
- Create `teleop-manager/backend/core/models/{entity}.py` extending `Base`
- Import in `teleop-manager/backend/core/models/__init__.py` respecting FK ordering
- Create Alembic migration: `alembic revision --autogenerate -m "add_{entity}_table"`

**New State Machine:**
- Add transition dict to `teleop-manager/backend/core/state_machines.py`
- Optionally add `{Entity}State` enum in same file
- Call `validate_transition(current, target, {ENTITY}_TRANSITIONS)` in feature layer before DB writes

**New Repository Method:**
- Add `@classmethod` to `teleop-manager/backend/core/repository/{entity}.py` accepting `db: AsyncSession` as first param
- Flush only; never commit inside repo methods

**New Background Task:**
- Add `@broker.task` function to `teleop-manager/backend/core/tasks.py`
- Use `async_session_factory()` context manager for DB access (not `get_db()`)

**New VLM Adapter:**
- Create `teleop-manager/backend/core/ensemble/adapters/{name}.py` extending `base.py`
- Register in `teleop-manager/backend/core/ensemble/adapters/registry.py`

**Utilities:**
- S3 client access: use `core.s3.get_s3_client()` or `get_s3_presign_client()`
- Config: access via `from core.config import settings` (or `get_s3_config()`, `MINIO_BUCKET`)
- Logging: `logger = logging.getLogger(__name__)` at top of each module

## Special Directories

**`.planning/`:**
- Purpose: GSD planning documents and phase plans
- Generated: No
- Committed: Yes

**`backend/core/migrations/versions/`:**
- Purpose: Alembic migration scripts; auto-generated but committed
- Generated: Yes (by `alembic revision`)
- Committed: Yes

**`backend/.import_linter_cache/`:**
- Purpose: Cache for `import-linter` tool that enforces import layer boundaries
- Generated: Yes
- Committed: No

**`backend/dora/dataflows/generated/`:**
- Purpose: Auto-generated DORA dataflow variants
- Generated: Yes
- Committed: Conditional

**`frontend/webapp/node_modules/` and `frontend/station/node_modules/`:**
- Generated: Yes (by `bun install`)
- Committed: No

---

*Structure analysis: 2026-02-22*
