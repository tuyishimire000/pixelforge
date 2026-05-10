# Pipeline — Standalone Dataset Ingestion Service

Self-contained microservice (zero imports from `app/` or `core/`) that handles uploading robotics datasets, detecting their format, validating them, converting them to a target format, and storing them in cloud storage.

## Technologies Used

| Technology | Purpose |
|---|---|
| **FastAPI** | HTTP API framework (5 REST endpoints) |
| **SQLAlchemy 2.0** (async) | ORM for the `ingestion_jobs` table |
| **Neon PostgreSQL** (`asyncpg`) | Serverless Postgres database |
| **Cloudflare R2** (S3-compatible) | Object storage for datasets (via `boto3`) |
| **arq** | Async task queue (Redis-backed) for background job processing |
| **Redis** | Job queue broker for arq workers |
| **Pydantic / pydantic-settings** | Config management + API response schemas |
| **python-jose** | JWT token decoding for authentication |
| **PyArrow** | Reading/validating Parquet files |
| **Forge** (custom library) | Dataset format conversion (Python API + CLI) |
| **robodm** (custom library) | Reading `.vla` files for post-conversion validation |
| **Uvicorn** | ASGI server for running the app standalone |

## What Each File Does

### Root-level files

| File | Purpose |
|---|---|
| `__init__.py` | Empty — makes `pipeline` a Python package |
| `app.py` | **Standalone entrypoint**. Loads `.env`, creates a `FastAPI` app, mounts the router at `/pipeline`. Patches `enqueue_ingestion` to run inline (no Redis needed for dev). Registers a stub `users` table for SQLAlchemy FK resolution. Runs on port `8100`. |
| `config.py` | **Settings singleton** via `pydantic-settings`. Reads env vars with `VERLET_` prefix: DB DSN, R2 credentials/endpoint/bucket, JWT secret/algorithm, Redis URL. |
| `deps.py` | **FastAPI dependency injection**: `get_db()` yields async DB sessions; `get_current_user()` decodes a JWT Bearer token and returns a lightweight user object with `.id`. |
| `routes.py` | **5 API endpoints**: `POST /ingest` (upload + enqueue), `GET /ingestions` (paginated list), `GET /ingestions/{id}` (poll status), `GET /ingestions/{id}/download` (presigned R2 URL), `DELETE /ingestions/{id}` (cleanup R2 + DB). |
| `service.py` | **Core orchestrator**. Two halves: (1) request-time `create_ingestion_job` stages the raw file to R2 and creates a DB record; (2) worker-time `run_ingestion` runs the full 8-stage pipeline (download → extract → detect → validate source → convert → validate output → upload → cleanup). Also has CRUD helpers for list/get/delete. |
| `worker.py` | **arq worker config**. Defines `process_ingestion` task that opens its own DB session and calls `run_ingestion`. Worker settings: max 2 concurrent jobs, 1-hour timeout, 3 retries, 30s health checks. |
| `ensure_table.py` | **One-shot migration script**. Runs `CREATE TABLE IF NOT EXISTS ingestion_jobs` with the full schema directly via raw SQL against Neon. |

### `db/` — Database Layer

| File | Purpose |
|---|---|
| `base.py` | `DeclarativeBase`, `UUIDMixin` (auto UUID v4 primary keys), `TimestampMixin` (auto `created_at` with server-side `now()`). |
| `session.py` | Creates the async SQLAlchemy engine from `NEON_DSN` with connection pooling (10 pool, 20 overflow, pre-ping, 1hr recycle). Exports `async_session_factory`. |
| `models/ingestion_job.py` | **`IngestionJob` ORM model** — 24 columns tracking: user ownership, source file metadata, detected format (format, episodes, robot type, cameras, FPS), conversion config, source/output validation results (JSONB), R2 output location, job lifecycle (status, stage, error, timestamps). FK to `users.id`. |

### `dataset/` — Format Detection, Validation, Conversion

| File | Purpose |
|---|---|
| `detector.py` | **Format auto-detection**. Inspects a directory: if it has `*.vla` files → `robodm`; if it has `meta/info.json` → `lerobot_vX_Y` (parses codebase version, counts parquet episodes, discovers camera dirs from MP4s, extracts FPS and robot type). Returns a `DetectionResult` dataclass. |
| `validator.py` | **Two validators**: (1) `validate_lerobot()` — pre-conversion checks on LeRobot datasets: info.json exists/parses, required fields present, version is v2.0/2.1/3.0, FPS > 0, parquets exist/readable/have `action`+`timestamp` columns/non-empty, MP4 count matches parquet count, episodes.jsonl count matches. (2) `validate_conversion()` — post-conversion checks: `.vla` files produced, episode count matches source parquets, files not empty/tiny (>1KB), size ratio 0.5%–5000%, optionally reads via `robodm` and compares frame counts. |
| `converter.py` | **Forge-based conversion** with two strategies: (1) `forge.convert()` Python API (preferred), (2) `forge` CLI subprocess fallback (1-hour timeout, 4 workers). Maps internal format names (e.g., `lerobot_v2_0` → `lerobot-v2`) to Forge names. Returns `ConversionResult` with success, strategy used, output file list, and error details. Supports target formats: `robodm`, `lerobot-v2`, `lerobot-v3`, `rlds`, `hdf5`, `zarr`. |

### `storage/` — Cloud Storage

| File | Purpose |
|---|---|
| `r2.py` | **`R2Client`** — wraps `boto3` S3 client configured for Cloudflare R2. Methods: `upload_file`, `download_file`, `delete_object`, `presigned_get` (1hr default), `upload_directory` (recursive, preserves structure), `delete_prefix` (paginated bulk delete). All methods are `async` but use synchronous boto3 calls underneath. |

### `queue/` — Job Queue

| File | Purpose |
|---|---|
| `arq.py` | Manages a **singleton arq Redis connection pool**. `enqueue_ingestion(job_id)` pushes a `process_ingestion` job to Redis for the arq worker to pick up. |

### `schemas/` — API Response Models

| File | Purpose |
|---|---|
| `ingestion.py` | **Pydantic models**: `IngestionResponse` (full job representation with all 24 fields, `from_attributes=True` for ORM compatibility) and `IngestionDownloadResponse` (presigned URL + filename + size). |

## End-to-End Flow

1. **User uploads** a dataset archive (zip/tar.gz) via `POST /ingest` with a JWT token
2. **Staging**: Raw file is saved to R2 under `staging/{job_id}/`, DB record created with `pending` status
3. **arq worker** picks up the job (or in dev mode, runs inline) and executes the 8-stage pipeline:
   - Download from R2 → Extract archive → Detect format (robodm or lerobot) → Validate source → Convert via Forge to target format (default: robodm/`.vla`) → Validate output → Upload source + converted to R2 → Cleanup staging
4. **Each stage** is committed to the DB so the frontend can **poll** `GET /ingestions/{id}` for real-time progress
5. **On completion**, user can get a **presigned download URL** via `GET /ingestions/{id}/download`
6. **Cleanup** via `DELETE /ingestions/{id}` removes both R2 objects and the DB record

## API Routes

| Method | Path | Function | Description |
|---|---|---|---|
| **POST** | `/ingest` | `ingest_dataset` | Upload file → stage in R2 → create DB job → enqueue arq worker |
| **GET** | `/ingestions` | `list_ingestions` | Paginated list of user's ingestion jobs |
| **GET** | `/ingestions/{job_id}` | `get_ingestion` | Get single ingestion job by ID (poll for status) |
| **GET** | `/ingestions/{job_id}/download` | `download_ingestion` | Generate R2 presigned download URL for completed output |
| **DELETE** | `/ingestions/{job_id}` | `delete_ingestion` | Delete R2 objects (output + staging) and remove DB row |

## Worker Pipeline Stages (`run_ingestion`)

| Step | Stage | Module | What happens |
|---|---|---|---|
| 1 | `downloading` | `storage/r2.py` | Pull staged file from R2 to tmp dir |
| 2 | `extracting` | `service.py` | Unzip `.zip` / `.tar.gz` / `.tgz` archives |
| 3 | `detecting` | `dataset/detector.py` | Inspect for `.vla` (robodm) or `meta/info.json` (lerobot) |
| 4 | `validating_source` | `dataset/validator.py` | Check lerobot structure: info.json fields, parquet readability, video count |
| 5 | `converting` | `dataset/converter.py` | `forge.convert()` Python API, falls back to `forge` CLI |
| 6 | `validating_output` | `dataset/validator.py` | Check `.vla` files exist, not empty, size ratio sane |
| 7 | `uploading` | `storage/r2.py` | Upload source + converted dirs to R2 under `ingestions/{job_id}/` |
| 8 | `cleaning_up` | `storage/r2.py` | Delete staging key from R2 |

## Environment Variables

All prefixed with `VERLET_`:

| Variable | Default |
|---|---|
| `VERLET_NEON_DSN` | `postgresql+asyncpg://verlet:verlet@localhost:5432/verlet` |
| `VERLET_R2_ACCESS_KEY_ID` | `""` |
| `VERLET_R2_SECRET_ACCESS_KEY` | `""` |
| `VERLET_R2_ENDPOINT_URL` | `""` |
| `VERLET_R2_BUCKET_NAME` | `robotics-datasets` |
| `VERLET_JWT_SECRET` | `change-me` |
| `VERLET_JWT_ALGORITHM` | `HS256` |
| `VERLET_REDIS_URL` | `redis://localhost:6379/0` |
