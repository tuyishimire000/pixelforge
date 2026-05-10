# Backend — Project Context

This is the shared backend codebase for the Verlet Teleop platform. It is a layered, domain-driven Python monolith designed so that **three different products** can be built from the same code, each deploying only the parts it needs.

---

## The Three Products

This backend powers three physically separate devices that work together to collect robotic teleoperation data at scale:

### 1. Cloud Server

**What it is:** A hosted server running the teleop manager API and the dataset ingestion pipeline.

**What it does:**
- Serves the manager web dashboard (task creation, collection assignment, QC review, operator metrics)
- Serves the station desktop app's API (auth, sync, upload tracking)
- Runs the dataset ingestion pipeline — accepts uploads, detects format, converts via Forge, stores in Cloudflare R2
- Periodically syncs Cloudflare R2 with the facility's local MinIO (so cloud has a copy of all collected data)
- Runs the VLM ensemble annotation pipeline (Claude, GPT-4o, Gemini) as background jobs
- Hosts the PostgreSQL database

**What it runs from this codebase:**
- `gateway/` — full FastAPI app with all 17 service routers
- `services/` — all services (auth, users, stations, tasks, collections, episodes, uploads, qc, annotations, ensemble, ingestion, dashboard, etc.)
- `core/` — all domain models, rules, workflows, infrastructure
- `products/cloud_server/` — mounts the ingestion service at `/api/cloud-server/v1/`

**Storage:** Cloudflare R2 (primary cloud storage) + remote access to facility MinIO via tunnel for presigned URLs and aggregation coordination.

**Docker:** Not yet containerized. Currently deployed directly on the host. Future: Dockerfile + compose for the FastAPI app, PostgreSQL, and background workers.

---

### 2. Workstation

**What it is:** A physical robot station — a desk with robot arms, cameras, and a compute unit. This is where operators sit and collect data.

**What it does:**
- Runs the Dora dataflow for real-time teleoperation (leader arm → teleop controller → follower arm @ 60Hz)
- Captures camera feeds (wrist RealSense + environment USB cameras @ 30Hz)
- Records episodes as LeRobot v2.1 datasets (Parquet + H.264 video) using the Rust recorder
- Communicates with the station desktop app (Tauri) over a Unix socket IPC protocol
- Does NOT run an HTTP API — all communication with the outside world goes through the management device on the LAN

**What it runs from this codebase:**
- `products/station/dora/` — all Dora dataflow operators (Python + Rust)
- `products/station/teleop_ipc/` — the IPC protocol schema (Pydantic v2, Unix socket, JSON messages)

**Storage:** Local filesystem only. Recorded datasets sit on disk until the station desktop app uploads them — directly to Cloudflare R2 (default) or to the facility's MinIO (LAN-only deployments).

**Docker:** None. Dora operators run natively on the workstation hardware (direct CAN bus and USB camera access). The station desktop app (Tauri) is a native binary.

---

### 3. Management Device

**What it is:** A laptop on the same LAN as the workstations. The operator or facility manager uses it to coordinate data collection sessions.

**What it does:**
- Runs MinIO locally — this is the facility's S3 staging area where all workstation uploads land
- Communicates with workstations over the LAN (station registration, heartbeat, lease management)
- Runs the facility manager worker — a background process that polls the cloud API for aggregation jobs and executes them locally with fast LAN access to MinIO
- Can run a local instance of the API for offline operation (workstations can collect and upload even when the cloud is unreachable)
- Syncs completed aggregations from local MinIO up to the cloud's R2

**What it runs from this codebase:**
- `gateway/` — FastAPI app (full or subset of services depending on online/offline mode)
- `services/` — core services (auth, stations, tasks, collections, episodes, uploads, sync)
- `core/` — all domain models, rules, workflows, infrastructure
- `products/facility_manager/worker/` — background worker that claims aggregation jobs from the cloud API and runs them against local MinIO

**Storage:** Local MinIO instance (S3-compatible). Receives uploads from workstations, stages datasets, syncs to cloud R2.

**Docker:** `docker-compose.minio.yml` runs the storage layer:

| Service | Container | Description |
| --- | --- | --- |
| `minio` | `teleop-minio` | S3-compatible object storage (API :9000, Console :9001) |
| `minio-setup` | `teleop-minio-setup` | One-shot sidecar — creates `teleop-staging` bucket + lifecycle policy |
| `minio-r2-sync` | `teleop-minio-r2-sync` | Continuous sync from MinIO → Cloudflare R2 (opt-in via `--profile sync`) |

```bash
# MinIO only (local dev)
docker compose -f docker-compose.minio.yml up -d

# MinIO + R2 sync (production — requires R2_* env vars in .env)
docker compose -f docker-compose.minio.yml --profile sync up -d
```

The sync sidecar is built from `Dockerfile.sync` (python:3.12-slim + boto3), runs `scripts/util/sync_minio_to_r2.py --loop`, and persists state on a `sync-state` Docker volume. It waits for MinIO's healthcheck before starting and auto-restarts on failure.

**Not yet containerized:** The FastAPI API (station-facing endpoints: auth, uploads, sync, heartbeat), PostgreSQL, and the facility manager worker all run directly on the host. A future `docker-compose.yml` would containerize these alongside the storage layer for a fully self-contained management device deployment.

---

## How the Three Products Connect

```
                         ┌──────────────────────┐
                         │     Cloud Server      │
                         │                       │
                         │  FastAPI (all services)│
                         │  PostgreSQL            │
                         │  Cloudflare R2         │
                         │  VLM Ensemble          │
                         │  Ingestion Pipeline    │
                         └───────────┬────────────┘
                                     │
                              internet / tunnel
                                     │
                         ┌───────────┴────────────┐
                         │   Management Device     │
                         │       (laptop)          │
                         │                         │
                         │  FastAPI (local API)    │
                         │  MinIO (local S3)       │
                         │  Facility Worker        │
                         └───────────┬─────────────┘
                                     │
                                    LAN
                          ┌──────────┼──────────┐
                          │          │          │
                    ┌─────┴────┐ ┌───┴──────┐ ┌─┴────────┐
                    │Station 1 │ │Station 2 │ │Station N │
                    │          │ │          │ │          │
                    │ Dora     │ │ Dora     │ │ Dora     │
                    │ dataflow │ │ dataflow │ │ dataflow │
                    │ (record) │ │ (record) │ │ (record) │
                    └──────────┘ └──────────┘ └──────────┘
```

**Data flow:**
1. Operator at a workstation records episodes → saved to local disk
2. Station desktop app uploads datasets directly to Cloudflare R2 (default) or to the facility's MinIO (LAN-only deployments)
3. For LAN deployments: facility worker aggregates datasets and syncs from MinIO to cloud R2
4. Cloud server runs ingestion pipeline, QC, and VLM annotation on the uploaded data
5. Managers review and approve on the web dashboard

---

## Codebase Structure

```
backend/
├── gateway/                     # FastAPI entry point — mounts all routers
│   └── main.py                  # SERVICE_REGISTRY, create_app(), lifespan
│
├── services/                    # 17 independent service modules
│   ├── auth/                    # Login, JWT refresh, register
│   ├── users/                   # User CRUD, approval workflow
│   ├── invitations/             # Email invitations (Resend API)
│   ├── stations/                # Station CRUD, heartbeat, TOFU approval
│   ├── tasks/                   # Task templates, robot configs
│   ├── collections/             # Collection lifecycle, assignment
│   ├── episodes/                # Recording status, camera video metadata
│   ├── uploads/                 # S3 upload tracking, SHA-256 verification
│   ├── trials/                  # Model evaluation results
│   ├── qc/                      # Quality control queue, auto-checks, manual review
│   ├── annotations/             # Annotation CRUD, segment updates
│   ├── assignments/             # Annotation task distribution
│   ├── ensemble/                # VLM pipeline triggers
│   ├── sync/                    # Station data sync (offline → server)
│   ├── ingestion/               # Dataset ingestion pipeline (R2)
│   ├── dashboard/               # Aggregate stats, operator metrics
│   ├── hardware/                # Camera modules, saved robot configs
│   └── vocabularies/            # Action label taxonomies
│
├── core/                        # Domain logic — never imports services or gateway
│   ├── domains/                 # 19 bounded contexts
│   │   ├── user/                #   model, repository, schema, auth
│   │   ├── station/             #   model, repository, schema (TOFU, heartbeat)
│   │   ├── task/                #   model, repository, schema
│   │   ├── episode/             #   model, repository, schema, lifecycle
│   │   ├── collection/          #   model, repository, schema
│   │   ├── upload/              #   model, repository, schema
│   │   ├── qc/                  #   model, repository, schema
│   │   ├── trial/               #   model, repository, schema
│   │   ├── annotation/          #   model, repository, schema
│   │   ├── ingestion/           #   model, repository, schema (ingestion jobs)
│   │   └── ...                  #   camera_module, invitation, vocabulary, etc.
│   ├── base/                    # DeclarativeBase + BaseRepository[T]
│   ├── models/                  # Model barrel (FK-ordered re-exports)
│   ├── repository/              # Repository barrel
│   ├── rules/                   # Pure functions: state machines, compatibility
│   ├── events/                  # Domain event bus (async, in-process)
│   ├── workflows/               # Cross-domain orchestrations (aggregation, background tasks)
│   ├── ensemble/                # VLM annotation pipeline (adapters, consensus, narration)
│   ├── infrastructure/          # Config, database, S3/MinIO clients
│   ├── integrations/            # External APIs (Resend email, Ed25519 crypto)
│   ├── middleware/              # Exception handlers, rate limiting
│   └── exceptions.py            # DomainError hierarchy
│
├── products/                    # Product boundaries — maps to the three deployment targets
│   ├── cloud_server/
│   │   └── routes.py            # Mounts ingestion service at /api/cloud-server/v1/
│   ├── teleop_manager/
│   │   └── routes.py            # Reserved — will mount manager-specific services
│   ├── station/
│   │   ├── routes.py            # Reserved — will mount station-specific services
│   │   ├── teleop_ipc/          # IPC protocol (Pydantic v2, Unix socket, JSON)
│   │   │   └── ipc_protocol.py  # Request/response message types, error codes
│   │   └── dora/                # Dora dataflow operators and configs
│   │       ├── operators/
│   │       │   ├── python/      # leader, follower, teleop_controller, camera, recorder, control
│   │       │   └── rust/        # teleop_recorder (Parquet + H.264, Arrow-rs, ffmpeg)
│   │       └── dataflows/       # YAML configs (teleop, recording, bimanual)
│   └── facility_manager/
│       └── worker/
│           ├── main.py          # Poll loop: claim jobs from cloud API, run aggregation locally
│           └── config.py        # API_URL, MINIO_*, S3_DEST_*, POLL_INTERVAL
│
└── testing-new/                 # Tests
    ├── api-tests/               # HTTP integration tests (httpx + SQLite)
    └── dora-operator-tests/     # Dora operator unit tests (mocked hardware)
```

---

## Architecture Rules

### Layer dependency direction

```
gateway/       → knows about services, composes them into one app
  ↓
services/      → knows about core, orchestrates multi-domain workflows
  ↓
core/          → knows about nothing above it, owns all domain logic
  ↓
products/      → uses core directly for domain-specific code (Dora, worker)
```

**Arrows only point down.** A service never imports from another service. Core never imports from services or gateway. Enforced by `import-linter` in CI.

### Domain structure

Each of the 19 bounded contexts in `core/domains/{name}/` has:

| File             | Purpose                                              |
| ---------------- | ---------------------------------------------------- |
| `model.py`       | SQLAlchemy ORM class                                 |
| `repository.py`  | Extends BaseRepository[T] with domain-specific queries|
| `schema.py`      | Pydantic request/response models                     |
| `lifecycle.py`   | Complex state transitions, cross-domain cascades      |

### Transaction ownership

- Repositories **flush** only, never commit
- Routes own the **commit** — if any step fails, the entire operation rolls back
- Lifecycle and workflow functions never commit

### State machines

Every entity with a lifecycle (episodes, collections, uploads, QC results, annotations) has a transition dictionary in `core/rules/state_machines.py`. All status changes must pass through `validate_transition()`.

---

## Tech Stack

| Component          | Technology                                      |
| ------------------ | ----------------------------------------------- |
| Language           | Python 3.11+                                    |
| Web framework      | FastAPI 0.115+                                  |
| Database           | PostgreSQL 16 (production), SQLite (testing)    |
| ORM                | SQLAlchemy 2.0.35+ (async, asyncpg)             |
| Migrations         | Alembic 1.14+                                   |
| Task queue         | taskiq 0.12.1 + taskiq-redis                    |
| Auth               | JWT (HS256) + Ed25519 (station signatures)       |
| Password hashing   | bcrypt via passlib                               |
| Rate limiting      | slowapi                                          |
| Robotics framework | Dora 0.4.1+                                     |
| Rust recorder      | Arrow-rs v53, ffmpeg-next v7, PyO3              |
| Email              | Resend API                                       |
| Cloud storage      | Cloudflare R2 (boto3)                            |
| Local storage      | MinIO (S3-compatible, Docker)                    |

---

## Storage Architecture

The platform uses a two-tier storage model. Stations upload directly to R2 by default; on first approval, the cloud API auto-provisions per-station R2 credentials. MinIO is used only for facility LAN deployments where direct internet upload is impractical.

### Cloud tier — Cloudflare R2 (default upload target)

- Primary storage for all datasets in production
- Stations upload directly after auto-provisioning credentials on approval
- Used by the ingestion pipeline for format conversion and archival
- `cloud_sync_status` defaults to `"direct"` for new uploads
- Configured via `TELEOP_R2_ENDPOINT_URL`, `TELEOP_R2_ACCESS_KEY_ID`, `TELEOP_R2_SECRET_ACCESS_KEY`, `TELEOP_R2_BUCKET_NAME`

### Local tier — MinIO (facility LAN deployments)

- S3-compatible object storage running on the management device
- Used when stations lack direct internet access (LAN-only facilities)
- Fast access for aggregation jobs (facility worker runs on the same machine)
- `sync_minio_to_r2.py` syncs data to R2 for facilities that haven't migrated to direct R2 upload
- Configured via `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET`

### Split-plane S3 access

The config in `core/infrastructure/config.py` supports split-plane deployments:

- `get_s3_config()` — server-side S3 ops (R2 by default, or MinIO for facility deployments)
- `get_s3_presign_config()` — client-facing presigned URLs (R2 by default)
- For facility LAN deployments: `MINIO_INTERNAL_ENDPOINT` vs `MINIO_EXTERNAL_ENDPOINT` control which address is used

---

## API Routes

### Legacy services (all at `/api/v1/`)

| Service      | Prefix                     | Key endpoints                              |
| ------------ | -------------------------- | ------------------------------------------ |
| Auth         | `/api/v1/auth`             | `POST /login`, `POST /refresh`             |
| Users        | `/api/v1/users`            | `GET /`, `PATCH /{id}`                     |
| Stations     | `/api/v1/stations`         | `POST /register`, `POST /heartbeat`        |
| Tasks        | `/api/v1/tasks`            | `GET /`, `POST /`, `PATCH /{id}`           |
| Collections  | `/api/v1`                  | `GET /task-collections`, `POST /`          |
| Episodes     | `/api/v1/episodes`         | `GET /`, `DELETE /{id}`                    |
| Uploads      | `/api/v1/dataset-uploads`  | `POST /`, `GET /`                          |
| QC           | `/api/v1/qc`               | `GET /queue`, `POST /{id}/approve`         |
| Sync         | `/api/v1/sync`             | `POST /push` (station → server)            |
| Dashboard    | `/api/v1/dashboard`        | `GET /stats`                               |
| WebSocket    | `/api/v1`                  | `WS /ws` (real-time station updates)       |
| Ensemble     | `/api/v1/ensemble-runs`    | VLM annotation pipeline triggers           |
| Annotations  | `/api/v1/annotations`      | Annotation CRUD                            |

### Product routes (new prefixes)

| Product        | Prefix                     | Current state                              |
| -------------- | -------------------------- | ------------------------------------------ |
| Cloud Server   | `/api/cloud-server/v1`     | Mounts ingestion service                   |
| Teleop Manager | `/api/teleop-manager/v1`   | Reserved (will mount manager services)     |
| Station        | `/api/station/v1`          | Reserved (will mount station services)     |

---

## Authentication

### JWT (operators and managers)

- Access token: 30-min TTL, HS256
- Refresh token: 7-day TTL, rotates on each refresh
- Fast operator switching without disconnecting hardware

### Ed25519 station identity (TOFU — Trust On First Use)

1. Station generates Ed25519 keypair locally
2. Registers with `POST /api/v1/stations/register` (public key + hardware fingerprint)
3. Admin approves registration
4. Subsequent requests signed with `X-Station-Signature` header
5. Server verifies against stored public key

---

## Dora Dataflow (Workstation)

### Operators

| Operator                    | Language | Purpose                                           |
| --------------------------- | -------- | ------------------------------------------------- |
| `leader_node`               | Python   | Teaching arm (CAN1) — reads joints/gripper @ 60Hz |
| `follower_node`             | Python   | Robot arm (CAN0) — executes commands @ 60Hz       |
| `teleop_controller`         | Python   | Transforms leader → follower (scaling, IK)        |
| `control_node`              | Python   | Unix socket IPC bridge with station desktop app   |
| `recorder_node`             | Python   | Recording orchestrator — forwards to Rust recorder|
| `camera_node`               | Python   | Camera input — RealSense/USB @ 30Hz               |
| `teleop_recorder`           | Rust     | High-perf dataset writer (Parquet + H.264)        |
| `lerobot_inference_node`    | Python   | VLA policy inference at runtime                   |

### Dataflow configs

Production dataflows are generated dynamically by the station app based on detected hardware.
`test_full_stack.yaml` is the only checked-in dataflow — a smoke test with dummy nodes (no hardware required).

### IPC protocol

- **Transport:** Unix socket at `/tmp/dora_teleop_control.sock`
- **Format:** JSON messages validated by Pydantic v2
- **Requests:** `AcquireLeaseRequest`, `StartRecordingRequest`, `StopRecordingRequest`, `EmergencyStopRequest`, etc.
- **Responses:** `LeaseGrantedResponse`, `AckResponse`, `RecordingStatusResponse`, `ErrorResponse`, etc.

### Output format — LeRobot v2.1

```
dataset/
├── data/chunk-000/
│   └── episode_000000.parquet       # observation.state, action (list<float32>)
├── videos/chunk-000/
│   ├── observation.images.wrist/
│   │   └── episode_000000.mp4
│   └── observation.images.env1/
│       └── episode_000000.mp4
└── meta/
    ├── info.json                     # Schema, total_episodes, fps
    ├── episodes.jsonl                # Per-episode metadata
    ├── tasks.jsonl                   # Task descriptions
    └── episodes_stats.jsonl          # Min/max/mean/std per episode
```

---

## Hardware

### Robot arms — I2RT YAM Pro (7-DOF)

| Role     | Bus  | Description                |
| -------- | ---- | -------------------------- |
| Leader   | CAN1 | Teaching handle (human)    |
| Follower | CAN0 | Actuated arm (robot)       |

### Cameras

| Camera        | Interface  | Resolution | FPS |
| ------------- | ---------- | ---------- | --- |
| Wrist         | RealSense  | 640x480    | 30  |
| Environment 1 | USB (P40A) | 640x480    | 30  |
| Environment 2 | USB (P40A) | 640x480    | 30  |

---

## Key Files

| File                                                  | What it does                                         |
| ----------------------------------------------------- | ---------------------------------------------------- |
| `gateway/main.py`                                     | FastAPI app factory, service registry, lifespan       |
| `core/infrastructure/config.py`                       | All settings (JWT, R2, MinIO, Redis, rate limits)     |
| `core/infrastructure/database.py`                     | Async SQLAlchemy engine, `get_db` dependency          |
| `core/infrastructure/s3.py`                           | boto3 client factories (internal + presign)           |
| `core/base/model.py`                                  | DeclarativeBase (circular-import firewall)             |
| `core/base/repository.py`                             | BaseRepository[T] generic CRUD                        |
| `core/rules/state_machines.py`                        | All transition dictionaries + `validate_transition()` |
| `core/domains/episode/lifecycle.py`                   | Episode state transitions, QC creation cascade        |
| `core/workflows/dataset_aggregation.py`               | Aggregation logic (shared by API and facility worker) |
| `core/ensemble/pipeline.py`                           | VLM annotation orchestration                          |
| `products/station/teleop_ipc/ipc_protocol.py`         | IPC message schema (requests, responses, error codes) |
| `products/station/dora/operators/rust/teleop_recorder` | Rust recorder (Parquet + H.264)                      |
| `products/facility_manager/worker/main.py`            | Facility worker poll loop                             |
| `docker-compose.minio.yml`                            | MinIO + setup + R2 sync sidecar (management device)   |
| `Dockerfile.sync`                                     | Container image for MinIO → R2 sync script            |
| `scripts/util/sync_minio_to_r2.py`                    | MinIO → R2 sync (runs standalone or in Docker)        |
| `minio-lifecycle.json`                                 | MinIO bucket lifecycle policy (auto-expiry rules)     |
