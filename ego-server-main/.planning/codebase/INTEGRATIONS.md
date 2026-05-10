# External Integrations

**Analysis Date:** 2026-02-22

## APIs & External Services

**AI / Vision-Language Models (Ensemble Pipeline):**
- Anthropic Claude Sonnet — VLM adapter for automated episode annotation
  - SDK: `anthropic` Python package
  - Auth env var: `ANTHROPIC_API_KEY` (required at runtime, read directly from `os.environ`)
  - Used in: `teleop-manager/backend/core/ensemble/adapters/claude.py`
- OpenAI GPT-4o-mini — VLM adapter (low-cost, high-TPM)
  - SDK: `openai` Python package (`AsyncOpenAI` client)
  - Auth env var: `OPENAI_API_KEY` (required at runtime)
  - Used in: `teleop-manager/backend/core/ensemble/adapters/gpt4o.py`
- Google Gemini 2.5 Pro — VLM adapter
  - SDK: `google-genai` Python package (`google.genai`)
  - Auth env var: `GEMINI_API_KEY` (required at runtime)
  - Used in: `teleop-manager/backend/core/ensemble/adapters/gemini.py`
- All three keys are required simultaneously; pipeline raises an error if any is missing

**Email:**
- Resend — transactional email for invitations, password resets, account approvals/rejections
  - SDK: `resend` Python package
  - Auth env var: `TELEOP_RESEND_API_KEY` (via `core.config.settings.resend_api_key`)
  - Sender address: `noreply@mail.verlet.co`
  - Used in: `teleop-manager/backend/core/features/email.py`
  - Gracefully degrades: emails are skipped (logged warning) if key is not set

**Robotics SDK:**
- I2RT SDK (`i2rt`) — communication with I2RT YAM Pro robot arms (leader/follower)
  - Source: `https://github.com/i2rt-robotics/i2rt.git` (git dependency, not PyPI)
  - Used in: `teleop-manager/backend/dora/operators/python/robot_interface.py`, `leader_node.py`, `follower_node.py`
  - Supported grippers: `yam_teaching_handle`, `crank_4310`, `linear_4310`, `linear_3507`

## Data Storage

**Primary Database:**
- PostgreSQL 16
  - Connection env var: `TELEOP_DATABASE_URL` (default: `postgresql+asyncpg://postgres:postgres@localhost:5432/teleop`)
  - Test DB env var: `TELEOP_TEST_DATABASE_URL` (used in CI: `postgresql+asyncpg://test:test@localhost:5432/teleop_test`)
  - Client: SQLAlchemy 2.x async engine with `asyncpg` driver
  - Pool: size 10, max_overflow 20, recycle 3600s, pre_ping enabled
  - Configured in: `teleop-manager/backend/core/database.py`

**Test Database:**
- SQLite (aiosqlite) — used for local test runs without PostgreSQL
  - Connection: `sqlite+aiosqlite:///./test.db`
  - Driver: `aiosqlite` via SQLAlchemy async

**Schema Migrations:**
- Alembic manages all schema changes
  - Migration scripts: `teleop-manager/backend/core/migrations/versions/`
  - Env: `teleop-manager/backend/core/migrations/env.py`
  - CI enforces `alembic upgrade head` + schema drift check on every push

**Object Storage:**
- MinIO (S3-compatible, self-hosted) — primary storage for dataset uploads, video recordings, Parquet files
  - API: S3 protocol; client: `boto3` (server-side), `aws-sdk-s3` (Tauri station side)
  - Internal endpoint env var: `MINIO_INTERNAL_ENDPOINT` or `MINIO_ENDPOINT` (default: `http://localhost:9000`)
  - External endpoint env var: `MINIO_EXTERNAL_ENDPOINT` (for presigned URLs reachable by clients)
  - Auth env vars: `MINIO_ACCESS_KEY` (default: `teleop-admin`), `MINIO_SECRET_KEY`
  - Bucket env var: `MINIO_BUCKET` (default: `teleop-staging`)
  - Region env var: `MINIO_REGION` (default: `us-east-1`)
  - Local dev setup: `teleop-manager/docker-compose.minio.yml` spins up MinIO + one-shot bucket creation sidecar
  - Server-side client factory: `teleop-manager/backend/core/s3.py`
  - Presigned URL client: `get_s3_presign_client()` in `teleop-manager/backend/core/s3.py`

**Destination S3 (Dataset Aggregation):**
- AWS S3 (real S3) — final destination bucket for aggregated LeRobot v2.1 datasets
  - Env vars: `S3_DEST_BUCKET`, `S3_DEST_REGION`, `S3_DEST_ACCESS_KEY`, `S3_DEST_SECRET_KEY`
  - Used by: `teleop-manager/backend/worker/` (aggregation worker polls API and uploads to S3)
  - Configured in: `teleop-manager/backend/worker/config.py`

**Caching / Task Queue Broker:**
- Redis — backing store for Taskiq async task queue (ensemble pipeline background jobs)
  - Env var: `REDIS_URL` (default: `redis://localhost:6379`)
  - Used as both queue (`ListQueueBroker`) and result backend (`RedisAsyncResultBackend`, 24h TTL)
  - Configured in: `teleop-manager/backend/core/ensemble/broker.py`

## Authentication & Identity

**User Auth (Custom JWT):**
- Implementation: custom JWT-based auth, no third-party identity provider
- JWT library: `python-jose` (HS256 algorithm)
- Password hashing: `bcrypt`
- Access token expiry: 30 minutes (configurable via `TELEOP_ACCESS_TOKEN_EXPIRE_MINUTES`)
- Refresh token expiry: 7 days (configurable via `TELEOP_REFRESH_TOKEN_EXPIRE_DAYS`)
- JWT secret: `TELEOP_JWT_SECRET` env var (must be changed in production)
- Middleware: `teleop-manager/backend/core/auth_middleware.py` — `get_current_user`, `require_role` FastAPI dependencies
- Bearer token stored in browser `localStorage` by the webapp API client (`teleop-manager/frontend/webapp/src/lib/api-client.ts`)

**Station Identity Auth (Ed25519 Signatures):**
- Each station generates an Ed25519 keypair at registration
  - Private key stored in OS keychain via `keyring` (Tauri/Rust)
  - Public key registered with API and stored in `stations.public_key_ed25519` (PostgreSQL)
- All station API requests include `X-Station-Signature` header (body signed with private key)
- Server-side verification: `teleop-manager/backend/core/station_auth.py` using PyNaCl (`nacl.signing.VerifyKey`)
- Station must be in `approved` status for data operations (`require_approved_station`)

**Worker Auth (Shared Secret):**
- Aggregation worker authenticates via `X-Worker-Secret` header
  - Env var: `WORKER_API_SECRET` (set on both API server and worker)
  - Validated with `hmac.compare_digest` to prevent timing attacks
  - Middleware: `require_worker_secret` in `teleop-manager/backend/core/auth_middleware.py`

## Hardware Integrations

**Intel RealSense Cameras:**
- SDK: `pyrealsense2 >= 2.56.5.9235`
- Used in Dora camera operators: `teleop-manager/backend/dora/operators/python/camera_node.py`

**NVIDIA GPU:**
- SDK: `nvml-wrapper 0.11` (Rust crate, wraps NVML)
- Used in Tauri station app for GPU detection/monitoring
- Configured in: `teleop-manager/frontend/station/src-tauri/Cargo.toml`

## Monitoring & Observability

**Error Tracking:**
- Not detected (no Sentry, Datadog, or similar SDK found)

**Logs:**
- Python `logging` module throughout backend
- Custom `_HeartbeatAccessFilter` suppresses noisy 200 OK heartbeat logs from uvicorn access log
- Configured in: `teleop-manager/backend/gateway/main.py`
- Rust `tracing` crate used in recording library; `env_logger` in Tauri station app

## CI/CD & Deployment

**CI Pipeline:**
- GitHub Actions — single workflow: `quality.yml` at `.github/workflows/quality.yml`
- Runs on: every branch push and PRs to `main`
- Steps:
  1. Spin up PostgreSQL 16 service container
  2. Install Python 3.12 + `pip install -e api/[dev]`
  3. `lint-imports` — architectural boundary enforcement
  4. `pytest tests/` — full test suite against PostgreSQL
  5. `alembic upgrade head` — migration smoke test
  6. Schema drift check via `backend/scripts/check-schema-drift.sh`

**Hosting:**
- Production platform not configured (no `railway.toml`, `render.yaml`, `fly.toml`, or `Procfile` detected)
- Previously used Railway (deleted `railway.toml` in current git diff)

## Webhooks & Callbacks

**Incoming:**
- None detected — no webhook receiver endpoints found

**Outgoing:**
- None detected — no outgoing webhook dispatch found

## Environment Configuration

**Required env vars for full production operation:**
- `TELEOP_DATABASE_URL` — PostgreSQL connection string
- `TELEOP_JWT_SECRET` — JWT signing secret (must be changed from default)
- `TELEOP_RESEND_API_KEY` — email delivery (optional; emails skip gracefully if absent)
- `MINIO_ENDPOINT` — MinIO S3 API address
- `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` — MinIO credentials
- `MINIO_BUCKET` — target bucket name
- `MINIO_INTERNAL_ENDPOINT` / `MINIO_EXTERNAL_ENDPOINT` — split-plane deployments
- `REDIS_URL` — Redis for Taskiq broker (ensemble pipeline)
- `ANTHROPIC_API_KEY` — Claude VLM (ensemble pipeline)
- `OPENAI_API_KEY` — GPT-4o-mini VLM (ensemble pipeline)
- `GEMINI_API_KEY` — Gemini VLM (ensemble pipeline)
- `WORKER_API_SECRET` — shared secret for aggregation worker
- `WORKER_API_URL` — URL where worker connects to API

**Secrets location:**
- Production secrets: not committed; managed via deployment platform env vars
- Local dev: `.env` file at working directory (loaded by pydantic-settings and dotenvy)

---

*Integration audit: 2026-02-22*
