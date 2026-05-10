# External Integrations

**Analysis Date:** 2026-02-06

## APIs & External Services

**Robot Control:**
- i2rt SDK - Robot communication interface
  - SDK/Client: `i2rt` Python package (from git: https://github.com/i2rt-robotics/i2rt.git)
  - Location: `dora/pyproject.toml` (robot control via Dora dataflow operators)
  - Integration: Used in Dora operators for robot state/command interface

**Camera & Sensor Hardware:**
- Intel RealSense SDK
  - SDK/Client: `pyrealsense2` 2.56.5.9235+
  - Location: `dora/pyproject.toml`
  - Integration: Camera feed acquisition in Dora dataflow operators

## Data Storage

**Databases:**
- PostgreSQL 16 (primary)
  - Connection: `TELEOP_DATABASE_URL` env var
  - Default: `postgresql+asyncpg://postgres:postgres@localhost:5432/teleop`
  - Client: `asyncpg` 0.30.0+ for async connection pooling
  - ORM: SQLAlchemy 2.0.35+ with async session factory at `api/database.py`
  - Schemas: Alembic migrations at `api/migrations/`
  - Tables: `users`, `sessions`, `stations`, `tasks`, `models`, `task_collections`, `episodes`, `dataset_uploads`, `qc_results`, `trials`

- SQLite (testing only)
  - Connection: `TELEOP_TEST_DATABASE_URL` (default: sqlite+aiosqlite:///./test.db)
  - Client: `aiosqlite` 0.20.0+ for async SQLite access
  - Usage: Unit/integration tests (see `api/tests/conftest.py`)

**File Storage:**
- MinIO (S3-compatible object storage)
  - Purpose: Dataset staging and QC storage
  - Integration: Schema fields in `api/models/upload.py` store `s3_bucket` and `s3_prefix`
  - Client: Rust `aws-sdk-s3` crate (planned in Tauri app for uploads)
  - Buckets: `teleop-staging` (uploads), `teleop-approved` (post-QC)
  - Status: Design-phase integration (not yet implemented in API)

**Caching:**
- Redis (planned for post-upload QC jobs)
  - Purpose: Task queue for dataset quality checking
  - Status: Design-phase integration (not yet implemented)
  - See: `PLATFORM_DESIGN.md` line 47

## Authentication & Identity

**Auth Provider:**
- Custom JWT-based authentication
  - Implementation: `api/services/auth_service.py`
  - Tokens: Access tokens (30 min expiry) + Refresh tokens (7 day expiry)
  - Algorithm: HS256 (configurable via `TELEOP_JWT_ALGORITHM`)
  - Secret: `TELEOP_JWT_SECRET` env var

**Station Identity:**
- Ed25519 keypair system (TOFU - Trust On First Use)
  - Purpose: Station registration and auth without centralized CA
  - Schema: `stations.public_key_ed25519` (TEXT), `stations.hardware_fingerprint` (TEXT)
  - Implementation: Design phase (not yet in code)
  - Library: `PyNaCl` 1.5.0+ available for Ed25519 operations

**Authorization:**
- Role-based access control (RBAC)
  - Roles: manager, operator, admin
  - User field: `api/models/user.py` - `role` field
  - Middleware: `api/middleware/auth.py` - `require_role()` dependency factory
  - HTTP scheme: Bearer token via `HTTPBearer` security scheme

## Monitoring & Observability

**Error Tracking:**
- Not detected - No error tracking service (Sentry, etc.) integrated

**Logs:**
- Approach: Built-in Python logging via Uvicorn and application code
- Framework: Standard Python `logging` module
- Database queries: SQLAlchemy `echo=False` by default in `api/database.py`

**Heartbeat/Status:**
- Real-time station monitoring via WebSocket at `api/routers/ws.py`
- Polling endpoint: GET `/api/v1/ws` with 2-second poll interval
- Status fields on stations: `status` (enum: offline/idle/active/error), `last_heartbeat` (timestamp)

## CI/CD & Deployment

**Hosting:**
- Not detected - No explicit CI/CD or hosting platform configured
- Development: Local testing only (`localhost:5432` for DB, ports 3000/1420 for UI)

**CI Pipeline:**
- Not detected - No GitHub Actions, GitLab CI, or similar configured

**Environment Configuration:**
- `.env` file approach for local development (file present at `api/.env`)
- Env vars: TELEOP_* prefix convention in `api/config.py`

## Environment Configuration

**Required env vars for API:**
- `TELEOP_DATABASE_URL` - PostgreSQL connection string
- `TELEOP_JWT_SECRET` - Secret key for token signing
- `TELEOP_JWT_ALGORITHM` - Token algorithm (default: HS256)
- `TELEOP_ACCESS_TOKEN_EXPIRE_MINUTES` - Token lifetime (default: 30)
- `TELEOP_REFRESH_TOKEN_EXPIRE_DAYS` - Refresh token lifetime (default: 7)
- `TELEOP_CORS_ORIGINS` - Comma-separated list of allowed origins

**Optional env vars:**
- `TELEOP_DATABASE_URL` can be overridden for test/prod databases
- MinIO/S3 credentials (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_ENDPOINT_URL) - not yet in config

**Secrets location:**
- Development: `.env` file at `api/` root (contains local credentials)
- Production: Environment variables injected by deployment platform
- Note: Default JWT secret in config ("change-me-in-production") must be overridden

## Webhooks & Callbacks

**Incoming:**
- None detected - No external webhook endpoints

**Outgoing:**
- WebSocket broadcast from API to connected clients (station updates)
- Location: `api/routers/ws.py`
- Format: JSON with type="station_update"
- Trigger: Polling-based (2-second intervals) not true server-sent events

**IPC (Inter-Process Communication):**
- Unix Socket IPC planned between Tauri app and Dora dataflow
- Status: Design-phase (not yet implemented)
- See: `PLATFORM_DESIGN.md` mentions "Unix Socket IPC" between station app and dataflow

## Data Flow Integrations

**Recording Pipeline:**
- Teleop Recorder (Rust library at `dora/operators/rust/teleop_recorder/`)
  - Output format: LeRobot v2.1 (Parquet-based dataset format)
  - Libraries: FFmpeg for video, Arrow2 for parquet writing
  - Integration: Python bindings via PyO3, called from Dora operators

**Model Inference:**
- VLA (Vision-Language-Action) inference
  - Planned models: OpenPi, XVLA, SmolVLA
  - Status: Schema and task templates exist (`api/models/task.py`) but inference not yet integrated
  - Deployment: Planned as Dora operator (`vla_inference_node`)

---

*Integration audit: 2026-02-06*
