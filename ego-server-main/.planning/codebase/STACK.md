# Technology Stack

**Analysis Date:** 2026-02-22

## Languages

**Primary:**
- Python 3.14+ — Backend API (FastAPI gateway + all 17 service modules under `teleop-manager/backend/`)
- TypeScript 5.8 — Station desktop app frontend (`teleop-manager/frontend/station/`)
- Rust 2021 edition — High-performance recording library (`teleop-manager/backend/dora/operators/rust/teleop_recorder/`) and Tauri station shell (`teleop-manager/frontend/station/src-tauri/`)

**Secondary:**
- Python 3.10+ — Dora dataflow operators (`teleop-manager/backend/dora/`)
- TypeScript (no strict version pin) — Webapp frontend (`teleop-manager/frontend/webapp/`)

## Runtime

**Backend:**
- Python 3.14+ (enforced in `teleop-manager/backend/uv.lock`, `requires-python = ">=3.14"`)
- Python 3.10+ for Dora operators (`teleop-manager/backend/dora/pyproject.toml`)
- Rust (compiled via Cargo/Maturin; produces PyO3 extension module `teleop_recorder`)

**Frontend - Webapp:**
- Bun (runtime + package manager + bundler) — serves `teleop-manager/frontend/webapp/src/index.ts` via `Bun.serve()`
- Hot module reloading via Bun's built-in HMR

**Frontend - Station:**
- Tauri 2 (Rust shell + Vite 7 dev server) — `teleop-manager/frontend/station/src-tauri/`
- TypeScript compiled via `tsc && vite build`

## Package Managers

**Python:** `uv` — lockfile at `teleop-manager/backend/uv.lock` (present, 3 lines — skeleton/partial lockfile)
**Node/Bun:** `bun` — lockfiles at `teleop-manager/frontend/webapp/bun.lock` and `teleop-manager/frontend/station/bun.lock`
**Rust:** `cargo` — `Cargo.toml` per crate; Maturin for Python extension module builds

## Frameworks

**Backend API:**
- FastAPI — async web framework; gateway at `teleop-manager/backend/gateway/main.py` mounts 17 service routers
- SQLAlchemy 2.x (async) — ORM with async engine/sessions (`teleop-manager/backend/core/database.py`)
- Alembic — database migrations (`teleop-manager/backend/core/migrations/`)
- Pydantic v2 — request/response schemas (`teleop-manager/backend/core/schemas/`)
- pydantic-settings — configuration via env vars (`teleop-manager/backend/core/config.py`)
- SlowAPI — rate limiting middleware (FastAPI integration)

**Backend Task Queue:**
- Taskiq + taskiq-redis — async background task queue for ensemble VLM pipeline (`teleop-manager/backend/core/ensemble/broker.py`)
- taskiq-fastapi — DI bridge between taskiq workers and FastAPI app

**Robotics / Dataflow:**
- Dora-RS 0.4.1+ — actor-based dataflow runtime for robot control (`teleop-manager/backend/dora/`)
- I2RT SDK (`i2rt`, from `https://github.com/i2rt-robotics/i2rt.git`) — I2RT YAM Pro robot arm SDK
- PyArrow 14+ / pyarrow.parquet — LeRobot v2.1 dataset format (Parquet files)
- OpenCV (opencv-python 4.8+) — camera frame processing in Dora operators
- pyrealsense2 2.56+ — Intel RealSense depth camera support

**Recording Library (Rust):**
- PyO3 0.21 — Python bindings for the Rust `teleop_recorder` crate
- ffmpeg-next 7.0 — video encoding
- Apache Arrow + Parquet (arrow 53, parquet 53) — dataset writing
- Rayon + crossbeam — parallel processing and lock-free queues
- Maturin 1.5+ — build system for PyO3 extension module

**Station Desktop App (Tauri):**
- Tauri 2 — cross-platform desktop shell
- Tokio 1 (full async) — async runtime in Rust backend
- aws-sdk-s3 1 — S3 uploads from station to MinIO
- ed25519-dalek 2.1 — station identity signing keys
- keyring 3.6 — OS keychain for credential storage
- reqwest 0.12 — HTTP client (rustls-tls) for API communication
- nvml-wrapper 0.11 — NVIDIA GPU detection/monitoring
- sysinfo 0.33 — system hardware info
- tokio-rusqlite 0.6 — local SQLite for station-side storage

**Frontend - Webapp:**
- React 19 — UI framework
- TanStack Query 5 — data fetching/caching
- TanStack Router 1.159 — type-safe routing
- TanStack Table 8 — data tables
- Zustand 5 — global state management
- Zundo 2 — undo/redo middleware for Zustand
- Radix UI — headless accessible components (`@radix-ui/*`)
- react-router-dom 7 — secondary routing (co-exists with TanStack Router in some views)
- Tailwind CSS 4 — utility-first styling
- Sonner 2 — toast notifications
- Lucide React 0.563 — icon library
- nuqs 2 — URL query string state management
- immer 11 + zundo — immutable state updates

**Frontend - Station:**
- React 19 — UI framework
- Zustand 5 — state management
- Radix UI — headless components
- Tailwind CSS 4 (via @tailwindcss/vite)
- Vite 7 + @vitejs/plugin-react — dev server and bundler

## Key Dependencies

**Critical (backend):**
- `fastapi` — entire API layer
- `sqlalchemy[asyncio]` + `asyncpg` — async PostgreSQL driver (connection strings use `postgresql+asyncpg://`)
- `aiosqlite` — async SQLite driver used for test database (`sqlite+aiosqlite:///./test.db`)
- `alembic` — schema migrations, run in CI and checked for drift
- `python-jose` — JWT encode/decode (`core.features.auth`)
- `bcrypt` — password hashing
- `PyNaCl` (`nacl`) — Ed25519 station signature verification (`core.station_auth`)
- `boto3` — S3/MinIO client for server-side object storage operations (`core.s3`)
- `anthropic` — Claude Sonnet VLM adapter (`core.ensemble.adapters.claude`)
- `openai` — GPT-4o-mini VLM adapter (`core.ensemble.adapters.gpt4o`)
- `google-genai` — Gemini 2.5 Pro VLM adapter (`core.ensemble.adapters.gemini`)
- `resend` — transactional email (`core.features.email`)
- `taskiq-redis` — background job queue backed by Redis
- `sentence-transformers` — embedding model for annotation boundary detection (`core.ensemble.embedding`)
- `ruptures` — change-point detection for ensemble boundary analysis
- `av` (PyAV) — video frame extraction for ensemble pipeline
- `pyarrow` — Parquet dataset reading in ensemble proprioception

**Infrastructure:**
- `pytest` + `pytest-asyncio` + `httpx[asyncio]` — test suite
- `pytest_asyncio` — async test fixtures
- `import-linter` (lint-imports) — architectural boundary enforcement in CI
- `slowapi` — API rate limiting

## Configuration

**Backend Environment:**
- All settings in `teleop-manager/backend/core/config.py` via `pydantic-settings`
- Env prefix: `TELEOP_` (e.g., `TELEOP_DATABASE_URL`, `TELEOP_JWT_SECRET`)
- MinIO vars use no prefix (shared with Docker Compose + Tauri): `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET`, `MINIO_REGION`
- `.env` file loaded automatically by pydantic-settings when present at working directory

**Station App:**
- `dotenvy` loads `.env` in the Tauri Rust backend
- Secrets stored in OS keychain via `keyring` crate

**Build:**
- Backend: `PYTHONPATH=backend` used throughout (no installed package structure — path-based imports)
- Dora recording library: built with Maturin (`maturin develop` or `maturin build --release`)
- Station frontend: `bun install && bun run tauri dev/build`
- Webapp: `bun install && bun --hot src/index.ts` (dev) / `bun run build.ts` (prod)

## Platform Requirements

**Development:**
- Python 3.14+ for backend API
- Rust toolchain (stable) + Maturin for recording library
- Bun (latest) for frontend
- PostgreSQL 16 for local DB (or Docker via CI `postgres:16`)
- MinIO running locally or via `docker compose -f teleop-manager/docker-compose.minio.yml up`
- Redis for background task queue (`REDIS_URL`, defaults to `redis://localhost:6379`)
- Optional: NVIDIA GPU + `nvml` for GPU monitoring in Station app

**Production:**
- Deployment platform not configured (no Railway/Render/Fly configs detected; deleted `railway.toml` in git status)
- FastAPI served via uvicorn (`uvicorn gateway.main:app` with `PYTHONPATH=backend`)
- MinIO or S3-compatible object storage required
- PostgreSQL required
- Redis required for ensemble pipeline task queue

---

*Stack analysis: 2026-02-22*
