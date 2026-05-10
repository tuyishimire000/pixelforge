# Teleop Manager

A distributed platform for coordinating teleoperation data collection across fleets of robotic stations. Managers create tasks and assign work to operators, who use a desktop application to control robot arms, record demonstration episodes, and upload datasets to centralized storage.

## Architecture

```
                          ┌─────────────────────┐
                          │   Manager Dashboard  │  (frontend/webapp/ — Bun + React)
                          │     localhost:3000    │
                          └──────────┬───────────┘
                                     │ REST + WebSocket
                          ┌──────────▼───────────┐
                          │     Central API       │  (backend/ — FastAPI + PostgreSQL)
                          │     localhost:8000    │
                          └──────────┬───────────┘
                            ┌────────┴────────┐
                            │                 │
               ┌────────────▼──┐        ┌─────▼──────────┐
               │  S3 Storage   │        │  Station App   │  (frontend/station/ — Tauri + React)
               │  R2 / MinIO   │        │  localhost:1420 │
               └───────────────┘        └───────┬────────┘
                                                │ Tauri IPC
                                        ┌───────▼────────┐
                                        │  Dora Dataflow  │  (products/station/dora/ — Python + Rust)
                                        │  Robot Control  │
                                        └────────────────┘
```

**Services:**

| Service | Directory | Tech Stack | Port | Purpose |
|---------|-----------|------------|------|---------|
| **API** | `backend/` (gateway + services + core) | FastAPI, PostgreSQL, SQLAlchemy | 8000 | Central coordination, auth, data management |
| **Station** | `frontend/station/` | Tauri 2, React 19, Rust | 1420 | Operator desktop app for robot control & recording |
| **Webapp** | `frontend/webapp/` | Bun, React 19, TanStack | 3000 | Manager dashboard for task & fleet management |
| **Dora** | `backend/products/station/dora/` | Dora framework, Python, Rust | — | Real-time robot operators & recording pipeline |
| **R2** | Cloudflare | S3-compatible storage | — | Dataset storage (production default) |
| **MinIO** | Docker | S3-compatible storage | 9000 | Dataset upload staging (local dev only) |

## Features

**Task Management** — Create data collection tasks, assign operators and stations, track progress across collections with target episode counts and due dates.

**Station Fleet** — Ed25519 identity with TOFU registration, admin approval workflow, real-time heartbeat monitoring, hardware fingerprinting.

**Teleoperation** — Single-arm (7-DOF) and bimanual (14-DOF) control of I2RT YAM Pro robot arms via CAN bus, with leader-follower mapping and emergency stop.

**Recording** — High-performance streaming H.264 encoding via Rust, LeRobot v2.1 dataset format (Parquet + MP4), episode finalization in under 2 seconds.

**Upload & Sync** — S3 multipart upload with SHA-256 manifests, offline-first SQLite queue, automatic sync drain on reconnection, upload progress tracking.

**Quality Control** — Automated QC checks (Hz variance, dropped frames, frozen frames), manual review queue with presigned video URLs, batch approve/reject.

**Multi-Operator Auth** — JWT access/refresh tokens with rotation, per-operator session persistence, fast operator switching without disconnecting hardware.

**Real-Time Dashboard** — WebSocket-powered station status updates, activity feed, episode/upload counters, system-wide overview stats.

## Quick Start

### Prerequisites

**Operating System:** Linux with systemd (Ubuntu 22.04+ recommended). The setup scripts use `systemctl` for PostgreSQL, `dpkg` for package detection, and `apt` for installation. macOS and Windows are not supported.

#### Required Software

| Dependency | Minimum Version | Install Command |
|------------|----------------|-----------------|
| Python | 3.11+ | `sudo apt install python3.12 python3.12-venv` |
| uv | latest | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Rust | 1.70+ | `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \| sh` |
| PostgreSQL | 16+ | `sudo apt install postgresql` |
| Docker + Compose | latest | [docs.docker.com](https://docs.docker.com/engine/install/) |
| Bun | 1.3+ | `curl -fsSL https://bun.sh/install \| bash` |
| FFmpeg | 4.4+ | `sudo apt install ffmpeg` |

> `setup.sh` will install uv, Rust, and Bun automatically if missing. You only need to pre-install Python, PostgreSQL, Docker, and FFmpeg.

#### System Packages (installed automatically by setup.sh)

`build-essential`, `pkg-config`, `clang`, `cmake`, `libavcodec-dev`, `libavformat-dev`, `libavutil-dev`, `libswscale-dev`, `libavdevice-dev`, `can-utils`, `v4l-utils`, `python3-dev`, `patchelf`

#### Optional (for Dora robotics)

| Dependency | Purpose | Install |
|------------|---------|---------|
| maturin | Build Rust-Python recorder | `uv tool install maturin` (auto-installed by setup.sh) |
| dora-cli | Robotics dataflow orchestrator | `cargo install dora-cli --locked` (auto-installed by setup.sh) |
| CAN utilities | Robot arm communication | `sudo apt install can-utils` |
| I2RT SDK | YAM Pro arm interface | Contact I2RT for SDK access |

### Setup

```bash
# Clone and run the unified setup script (idempotent, safe to re-run)
git clone <repo-url> teleop-manager
cd teleop-manager

# Linux
bash scripts/dev/setup.sh --dev    # --dev starts local Postgres + MinIO
```

This runs a 10-step onboarding:
1. System dependencies
2. Environment files (`.env` with generated JWT secret)
3. API Python deps (`uv sync`)
4. Dora Python deps
5. Station JS deps (`bun install`)
6. Webapp JS deps (`bun install`)
7. PostgreSQL (start, create databases)
8. MinIO (Docker Compose)
9. Database migrations (Alembic)
10. Rust recorder build (`maturin develop --release`)

Use `--dev` to start local PostgreSQL + MinIO (omit for station-only or facility setups where DB/MinIO run elsewhere). Use `--check` to validate without installing, `--skip-dora` / `--skip-station` to skip components.

### Known Gotchas

**PYTHONPATH:** `uv run` does NOT add the current directory to `sys.path`. The setup and dev scripts handle this automatically, but if you run `alembic` or `uvicorn` manually, you must set:
```bash
export PYTHONPATH="/path/to/teleop-manager/backend"
```

**First Build Time:** The first time you run `./dev.sh`, the Tauri desktop app (`frontend/station/`) compiles its Rust backend. This takes **2-5 minutes** on a typical machine. Subsequent launches are fast (~5 seconds). The dev script waits up to 120 seconds for this.

**Rust Recorder Build:** The `maturin develop --release` step in `setup.sh` (step 9) compiles the H.264 encoder and Parquet writer from Rust source. First build takes **3-8 minutes**.

**MinIO Bucket (local dev only):** The `teleop-staging` bucket is created automatically by a setup sidecar container defined in `docker-compose.minio.yml`. You do not need to create it manually. If MinIO starts but the bucket is missing, restart MinIO: `docker compose -f docker-compose.minio.yml down && docker compose --env-file .env -f docker-compose.minio.yml up -d`. In production, Cloudflare R2 is used instead -- no local MinIO is needed.

### Start Development

**Linux:**
```bash
./scripts/dev/dev.sh              # Start all services
./scripts/dev/dev.sh --seed       # Start + seed test data
./scripts/dev/dev.sh stop         # Stop all services
./scripts/dev/dev.sh status       # Show status
./scripts/dev/dev.sh logs         # Tail all logs
./scripts/dev/reset.sh            # Wipe all state
```

**macOS:**
```bash
./scripts/mac/start.sh              # Start all services
./scripts/mac/start.sh --seed       # Start + seed test data
./scripts/mac/stop.sh               # Stop all services
./scripts/mac/stop.sh status        # Show status
./scripts/mac/reset.sh              # Wipe all state
```

See [`scripts/mac/README.md`](scripts/mac/README.md) for per-service (backend/frontend) commands.

Access the services:
- **API docs**: http://localhost:8000/docs
- **Manager dashboard**: http://localhost:3000
- **Station app**: launches as Tauri desktop window
- **MinIO console**: http://localhost:9003

## Environment Configuration

The root `.env` file is the base configuration, auto-generated by `setup.sh` and loaded by all services. For station apps, profile-specific overrides (`.env.dev`, `.env.production`) are loaded on top when `TELEOP_PROFILE` is set — see **Station Profiles** below.

| Variable | Default | Description |
|----------|---------|-------------|
| `TELEOP_DATABASE_URL` | `postgresql+asyncpg://...localhost:5432/teleop` | PostgreSQL connection |
| `TELEOP_JWT_SECRET` | (generated) | HMAC secret for JWT signing |
| `TELEOP_ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Access token TTL |
| `TELEOP_REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token TTL |
| `TELEOP_CORS_ORIGINS` | `["http://localhost:3000","http://localhost:1420"]` | Allowed CORS origins |
| `R2_ENDPOINT_URL` | — | Cloudflare R2 endpoint (production default) |
| `R2_ACCESS_KEY_ID` | — | R2 access key |
| `R2_SECRET_ACCESS_KEY` | — | R2 secret key |
| `R2_BUCKET_NAME` | `robotics-datasets` | R2 bucket name |
| `MINIO_ENDPOINT` | `http://localhost:9002` | S3 endpoint (local development) |
| `MINIO_ACCESS_KEY` | `teleop-admin` | S3 access key (local development) |
| `MINIO_SECRET_KEY` | `changeme-in-production` | S3 secret key (local development) |
| `MINIO_BUCKET` | `teleop-staging` | Upload bucket (local development) |
| `RECORDER_DATASET_ROOT` | (set at setup) | Absolute path for recordings |

## Station Profiles

The station app supports **environment profiles** for running independent dev and production instances side by side. Each profile gets isolated auth, upload queues, and config.

**Setup:**
```bash
bash scripts/station/setup.sh          # Interactive: prompts for profile (dev/production)
bash scripts/station/setup.sh --profile dev  # Non-interactive
```

**Launch:**
```bash
TELEOP_PROFILE=dev bun run tauri dev          # Dev instance (→ .env.dev)
TELEOP_PROFILE=production bun run tauri dev   # Production instance (→ .env.production)
```

Each profile creates:
- `.env.<profile>` — MinIO endpoint, API URL, credentials
- Isolated app data directory (`profiles/<profile>/`) — identity, auth tokens, SQLite upload queue, hardware config

## Seed Data

Running `./dev.sh --seed` creates:

| Account | Email | Password | Role |
|---------|-------|----------|------|
| Admin | `admin@teleop.local` | `admin123` | admin |
| Manager | `manager@teleop.local` | `manager123` | manager |
| Operator | `operator@teleop.local` | `operator123` | operator |

Plus 2 stations, 2 tasks, and 1 collection.

## Authentication

The platform uses dual authentication:

- **Operators** authenticate with JWT bearer tokens (access + refresh with rotation)
- **Stations** authenticate with Ed25519 signatures (TOFU registration + admin approval)

Both are required for station-originated requests — the JWT identifies *who*, the signature proves *which station*.

## Data Flow

```
1. Manager creates Task + Collection (webapp)
2. Operator logs in at Station, sees assigned collection
3. Operator acquires hardware lease, enables teleop
4. Leader arm movements map to follower arm (Dora dataflow)
5. Operator starts recording — cameras + joint state stream to Rust recorder
6. On stop, episode finalizes: H.264 video + Parquet data (LeRobot v2.1)
7. Episode queued for S3 upload — multipart with SHA-256 manifest
8. API tracks episode status, upload progress, QC results
9. Manager reviews episodes in QC queue (webapp)
```

## Dataset Format

Episodes are recorded in **LeRobot v2.1** format:

```
dataset/
├── data/chunk-000/
│   └── episode_000000.parquet      # observation.state, action, timestamps
├── videos/chunk-000/
│   ├── observation.images.wrist/
│   │   └── episode_000000.mp4      # H.264 video per camera
│   └── observation.images.env1/
│       └── episode_000000.mp4
└── meta/
    ├── info.json                    # Dataset config, features schema
    ├── episodes.jsonl               # Per-episode metadata
    ├── tasks.jsonl                  # Task descriptions
    └── episodes_stats.jsonl         # Per-episode statistics
```

For training with LeRobot 0.4.3+ (requires v3.0), use the included converter:
```bash
python -m lerobot.datasets.v30.convert_dataset_v21_to_v30 \
  --repo-id dataset-name --root /path/to/datasets --push-to-hub 0
```

## Service Documentation

- [`backend/ARCHITECTURE.md`](backend/ARCHITECTURE.md) — Backend architecture guide (layers, conventions, import rules)
- [`frontend/station/README.md`](frontend/station/README.md) — Operator desktop app (commands, stores, recording)
- [`frontend/webapp/README.md`](frontend/webapp/README.md) — Manager dashboard (pages, design system, data layer)
- [`docs/FACILITY_SETUP.md`](docs/FACILITY_SETUP.md) — Facility deployment guide (server + station setup)

## Project Structure

The backend follows a **layered, domain-driven architecture**. See [`backend/ARCHITECTURE.md`](backend/ARCHITECTURE.md) for full conventions and import rules.

```
teleop-manager/
├── frontend/
│   ├── webapp/                        # Manager dashboard SPA
│   │   ├── src/pages/                 #   Page components (20+ pages)
│   │   ├── src/components/            #   Shared UI components
│   │   ├── src/lib/                   #   API client, types, utilities
│   │   ├── src/stores/                #   Zustand stores (timeline editor)
│   │   └── src/hooks/                 #   Custom React hooks
│   └── station/                       # Tauri desktop app
│       ├── src/                       #   React frontend (components, stores, hooks)
│       └── src-tauri/src/             #   Rust backend (commands, IPC, uploads, auth)
├── backend/
│   ├── gateway/                       # Single FastAPI entry point
│   │   └── main.py                    #   Mounts all service routers, CORS, rate limiting
│   ├── services/                      # 17 independent service modules
│   │   ├── auth/                      #   Login, register, JWT refresh, password reset
│   │   ├── users/                     #   User management, approval workflow
│   │   ├── invitations/               #   Email invitations
│   │   ├── stations/                  #   Station CRUD, heartbeat, TOFU approval
│   │   ├── tasks/                     #   Task templates, robot config
│   │   ├── collections/               #   Collection lifecycle, batch create, assignment
│   │   ├── episodes/                  #   Episode recording status, camera videos
│   │   ├── uploads/                   #   S3 upload tracking, verification
│   │   ├── trials/                    #   Model evaluation results
│   │   ├── qc/                        #   Quality control queue, auto-checks, review
│   │   ├── annotations/               #   Annotation CRUD, segment updates
│   │   ├── assignments/               #   Annotation assignment distribution
│   │   ├── ensemble/                  #   VLM pipeline triggers, run results
│   │   ├── hardware/                  #   Camera modules, saved robot configs
│   │   ├── vocabularies/              #   Action label taxonomies
│   │   ├── sync/                      #   Station data sync endpoints
│   │   └── dashboard/                 #   Aggregate stats, operator metrics
│   ├── core/                          # All domain logic (dependency arrows point down)
│   │   ├── base/                      #   DeclarativeBase + BaseRepository[T]
│   │   ├── domains/                   #   19 bounded contexts (model + repo + schema + lifecycle)
│   │   │   ├── episode/               #     model.py, repository.py, schema.py, lifecycle.py
│   │   │   ├── user/                  #     model.py, repository.py, schema.py, auth.py, middleware.py
│   │   │   ├── qc/                    #     model.py, repository.py, schema.py, analysis.py
│   │   │   └── ...                    #     (19 total: annotation, camera_module, collection, etc.)
│   │   ├── models/                    #   Barrel re-export of all ORM models (FK-ordered)
│   │   ├── repository/                #   Barrel re-export of all repositories
│   │   ├── rules/                     #   State machines, compatibility checks (pure functions)
│   │   ├── events/                    #   Domain event bus (types + async dispatcher)
│   │   ├── workflows/                 #   Cross-domain orchestrations, background tasks
│   │   ├── ensemble/                  #   VLM annotation pipeline (adapters, consensus, narration)
│   │   ├── infrastructure/            #   Config, database engine, S3 clients
│   │   ├── integrations/              #   External APIs (Resend email, Ed25519 crypto)
│   │   ├── middleware/                #   Exception handlers, rate limiting
│   │   ├── exceptions.py              #   DomainError hierarchy (404, 409, 403, 422)
│   │   └── migrations/                #   Alembic database migrations
│   ├── products/                      # Future service boundaries
│   │   ├── teleop_manager/            #   /api/teleop-manager/v1/* routes
│   │   ├── station/                   #   /api/station/v1/* routes + Dora operators
│   │   └── facility_manager/          #   Background worker for multi-facility deployments
│   └── testing-new/                   # Test suite
│       ├── api-tests/                 #   HTTP integration tests (httpx + SQLite)
│       └── dora-operator-tests/       #   Unit tests for Dora operators (no hardware)
├── scripts/
│   ├── dev/                           # Local development
│   │   ├── setup.sh                   #   Dev environment onboarding (10 steps)
│   │   ├── dev.sh                     #   Service orchestrator (start/stop/status/logs)
│   │   ├── prod.sh                    #   Prod frontends alongside dev
│   │   ├── reset.sh                   #   Data reset (keep .env)
│   │   └── clean.sh                   #   Full reset (removes .env)
│   ├── facility/                      # Facility deployment
│   │   ├── setup.sh                   #   MinIO + Tailscale + nginx
│   │   └── nginx.conf.template        #   nginx config template
│   ├── station/                       # Station PC onboarding
│   │   ├── setup.sh                   #   Station setup (profiles + Tauri + Dora)
│   │   └── detect-can.sh             #   CAN bus detection
│   ├── util/                          # Cross-environment utilities
│   │   ├── bootstrap.sh               #   Create first admin user
│   │   ├── db-reset.sh               #   Database reset and migration
│   │   └── sync_minio_to_r2.py       #   MinIO → R2 sync
│   └── mac/                           # macOS scripts
│       ├── start.sh / stop.sh         #   Unified start/stop
│       ├── reset.sh                   #   Full state wipe
│       ├── backend/                   #   Backend-only start/stop
│       └── frontend/                  #   Frontend-only start/stop
├── docs/                              # Reference documentation
│   ├── HARDWARE.md                    #   Physical deployment specs
│   ├── QC.md                          #   Automated quality metrics
│   └── PLATFORM_DESIGN.md            #   System architecture overview
└── docker-compose.minio.yml           # MinIO object storage
```

## Troubleshooting

| Problem | Cause | Fix |
|---------|-------|-----|
| `ModuleNotFoundError: No module named 'core'` | PYTHONPATH not set | `export PYTHONPATH="/path/to/teleop-manager/backend"` |
| Station app shows blank window for minutes | First Tauri/Rust build in progress | Wait 2-5 minutes, check `./dev.sh logs station` |
| MinIO says "bucket not found" (local dev) | Sidecar container hasn't run yet | Restart: `docker compose -f docker-compose.minio.yml down && docker compose --env-file .env -f docker-compose.minio.yml up -d`. Not applicable when using R2. |
| PostgreSQL "connection refused" | Service not running | `sudo systemctl start postgresql` |
| `alembic` "not up to date" | Migrations need running | `PYTHONPATH=$PWD/backend uv run --project backend alembic -c backend/alembic.ini upgrade head` |
| Port already in use (e.g., 8000) | Previous session still running | `./dev.sh stop` then `./dev.sh` |
| `dora: command not found` | cargo bin not in PATH | `export PATH="$HOME/.cargo/bin:$PATH"` or open new terminal |
| `maturin: command not found` | Tool not installed | `uv tool install maturin` |
| `--seed` crashes with duplicate key | Seed data already exists | Safe to ignore -- data is already seeded |
