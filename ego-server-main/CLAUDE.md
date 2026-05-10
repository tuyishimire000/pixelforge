# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Teleop Manager — a distributed platform for coordinating teleoperation data collection across fleets of robotic stations. Managers create tasks, operators use a desktop app to control robot arms, record demonstration episodes, and upload datasets to centralized storage.

All development happens inside `teleop-manager/`.

## Architecture

Four physically separate deployments share one codebase:

1. **Central API** (`backend/`) — FastAPI + PostgreSQL, task management, auth, QC, VLM annotation
2. **Station App** (`frontend/station/`) — Tauri 2 desktop client (Rust backend + React frontend)
3. **Manager Dashboard** (`frontend/webapp/`) — Bun + React SPA
4. **Ego Recorder** (`frontend/ego/`) — Tauri 2 desktop client for egocentric camera recording + upload

Plus a **Dora dataflow** layer (`backend/products/station/dora/`) for real-time robot control, a **Rust recorder** (`backend/products/station/dora/operators/rust/teleop_recorder/`) providing high-performance H.264 encoding via PyO3, and an **ego-recorder** submodule (`ego-recorder/`) providing the C++ capture binary and Rust format libraries (`.egorec` parsing, LeRobot export).

### Backend Layering (strictly enforced by import-linter)

```
gateway/      → mounts all service routers, CORS, rate limiting
services/     → 17 independent modules (never cross-import each other)
core/         → all domain logic (never imports from services or gateway)
  domains/    → 19 bounded contexts (model + repo + schema + lifecycle)
  rules/      → pure functions (state machines, compatibility)
  events/     → domain event bus
  workflows/  → cross-domain orchestrations
  base/       → DeclarativeBase + BaseRepository[T] (circular-import firewall)
  infrastructure/ → config, database, S3
```

**The rule: arrows only point down.** `import-linter` enforces this in CI.

### Service Module Convention

Each service follows: `services/{name}/app.py` (FastAPI sub-app), `routes.py` (endpoints), optionally `workflows.py` and `schema_{name}.py`.

### Domain Convention

Each domain: `core/domains/{name}/model.py` (ORM), `repository.py` (extends BaseRepository[T]), `schema.py` (Pydantic), optionally `lifecycle.py` (state transitions).

Import models from barrels: `from core.models import Episode`, repos from `from core.repository import EpisodeRepo`. Import base classes directly: `from core.base.model import Base`, `from core.base.repository import BaseRepository`.

## Common Commands

All commands assume you're in `teleop-manager/`.

### Development

```bash
./scripts/dev/dev.sh              # Start all services
./scripts/dev/dev.sh --seed       # Start + seed test data
./scripts/dev/dev.sh stop         # Stop all
./scripts/dev/dev.sh status       # Health check
./scripts/dev/dev.sh logs api     # Tail specific service logs
```

### Backend (from `teleop-manager/backend/`)

```bash
# Run tests
PYTHONPATH=. python -m pytest tests/ -v --tb=short

# Run a single test file
PYTHONPATH=. python -m pytest tests/test_auth.py -v

# Run a single test
PYTHONPATH=. python -m pytest tests/test_auth.py::test_login -v

# Architectural boundary check
PYTHONPATH=. lint-imports

# Run API server manually
PYTHONPATH=. uvicorn gateway.main:app --reload --port 8000

# Database migrations
PYTHONPATH=. alembic -c api/alembic.ini upgrade head

# Generate new migration
PYTHONPATH=. alembic -c api/alembic.ini revision --autogenerate -m "description"

# Check schema drift
PYTHONPATH=. ./scripts/check-schema-drift.sh
```

### Frontend Webapp (from `teleop-manager/frontend/webapp/`)

```bash
bun install
bun run dev        # Dev server on :3000
bun run build
```

### Frontend Station (from `teleop-manager/frontend/station/`)

```bash
bun install
bun run dev        # Vite dev on :1420
bun run tauri dev  # Full Tauri app (compiles Rust, first build takes 2-5 min)
```

### Frontend Ego Recorder (from `teleop-manager/frontend/ego/`)

```bash
bun install
bun run dev        # Vite dev on :1422
bun run tauri dev  # Full Tauri app (compiles Rust, first build takes 2-5 min)
```

### Rust Recorder (from `backend/products/station/dora/operators/rust/teleop_recorder/`)

```bash
maturin develop --release   # Build PyO3 extension
```

### Setup

```bash
bash scripts/dev/setup.sh           # Full onboarding (idempotent)
bash scripts/dev/setup.sh --check   # Validate only
bash scripts/dev/setup.sh --skip-dora --skip-station  # Backend only
```

## CI Quality Gates

Defined in `.github/workflows/quality.yml`, all run from `teleop-manager/backend/`:

1. **lint-imports** — architectural boundary enforcement
2. **pytest** — full test suite against PostgreSQL
3. **alembic upgrade head** — migrations apply cleanly
4. **schema drift check** — no unmigrated model changes

## Critical Gotcha: PYTHONPATH

`uv run` does NOT add the current directory to `sys.path`. When running backend tools manually, always:
```bash
export PYTHONPATH="/path/to/teleop-manager/backend"
```
The `setup.sh` and `dev.sh` scripts handle this automatically.

## Tech Stack Quick Reference

| Component | Stack |
|-----------|-------|
| Backend API | FastAPI, SQLAlchemy 2 (async), asyncpg, PostgreSQL 16+ |
| Auth | JWT (HS256) for operators, Ed25519 (TOFU) for stations |
| Storage | Cloudflare R2 (production default), MinIO (facility-local/dev), boto3 |
| Webapp | Bun, React 19, TanStack Query/Table, Zustand, Tailwind 4, shadcn/ui |
| Station | Tauri 2, React 19, Zustand, Tailwind 4, Vite 7 |
| Ego Recorder | Tauri 2, React 19, Zustand, Tailwind 4, Vite 7 |
| Recorder | Rust + PyO3, ffmpeg-next, parquet |
| Robot Control | Dora dataflow framework |
| Testing | pytest + pytest-asyncio (asyncio_mode = "auto") |
| Background Jobs | taskiq + arq |

## Key Files

- `backend/ARCHITECTURE.md` — full backend conventions and import rules
- `backend/PROJECT.md` — three-product system overview
- `frontend/webapp/CLAUDE.md` — Bun-specific conventions (prefer Bun over Node.js for webapp)
- `.env` (root of `teleop-manager/`) — single source of truth for all config; `R2_*` vars are primary storage config, `MINIO_*` for local dev/facility
- `docker-compose.minio.yml` — MinIO S3 storage (local dev and facility LAN only; production stations upload directly to R2)

## Storage

Stations upload directly to Cloudflare R2 by default. On first approval, stations auto-provision R2 credentials from the cloud API. MinIO is used only for local development and facility LAN deployments where direct internet upload is impractical. The `cloud_sync_status` field defaults to `"direct"` for new uploads. See `backend/PROJECT.md` for the full two-tier storage architecture.

## Webapp Conventions

The webapp uses Bun exclusively. Prefer Bun APIs over Node.js equivalents: `bun install` not `npm install`, `bun run` not `npm run`. Bun auto-loads `.env` — don't use dotenv.

## Frontend Conventions

- **Never use raw HTML `<select>` elements.** Always use the shadcn/ui `Select` component (`@/components/ui/select`). Native `<select>` renders with OS-default styling that breaks in dark mode. The shadcn Select uses Radix primitives with proper theme tokens.
- Radix Select does not support empty string `""` as a `SelectItem` value. Use a sentinel like `"all"` or `"auto"` and convert at the `onValueChange` boundary.

## Dataset Format

Episodes use LeRobot v2.1: Parquet files for observation/action data, H.264 MP4 per camera, JSON metadata in `meta/`.
