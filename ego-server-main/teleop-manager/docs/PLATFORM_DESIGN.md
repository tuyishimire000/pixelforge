# Teleop Manager Platform -- System Design & Phased Implementation Plan

## Architecture Overview

```
                        +-------------------+
                        |   PostgreSQL DB   |
                        +--------+----------+
                                 |
                        +--------+----------+
                        | Central API       |
                        | (FastAPI + Python) |
                        +---+----------+----+
                            |          |
              +-------------+          +-------------+
              |                                      |
    +---------+---------+               +------------+----------+
    | Manager Dashboard |               | Tauri Operator App    |
    | (Next.js)         |               | (React + TypeScript)  |
    | - Task management |               | - Robot control       |
    | - Progress monitor|               | - Camera feeds        |
    | - Data review     |               | - Recording           |
    +-------------------+               | - VLA inference       |
                                        +-------+---------------+
                                                |
                                        Unix Socket IPC
                                                |
                                        +-------+---------------+
                                        | Dora Dataflow         |
                                        | (Existing operators)  |
                                        | - teleop_controller   |
                                        | - recorder_node       |
                                        | - camera_node         |
                                        | - control_node        |
                                        | - vla_inference_node  |
                                        +-----------------------+
```

**Tech Stack:**
- Central API: **Python / FastAPI** + SQLAlchemy async
- Database: **PostgreSQL 16**
- Manager Dashboard: **Next.js** (React, TypeScript, SSR)
- Operator App: **Tauri** (Rust backend + React/TypeScript frontend)
- Real-time: WebSocket (FastAPI) + outbox pattern (LISTEN/NOTIFY MVP, swappable to Redis/NATS)
- Robot Control: Existing Dora dataflow (unchanged)
- Dataset Storage: **MinIO** (self-hosted S3-compatible object storage) for staging + QC
- Task Queue: **Redis** for post-upload QC jobs
- S3 Client: `aws-sdk-s3` (Rust crate) in Tauri app
- Station Identity: **Ed25519** keypair (TOFU registration)

---

## Database Schema

Core entities and relationships:

```sql
-- Users & Auth
users (id UUID PK, email, display_name, password_hash,
       role ['manager','operator','admin'],
       is_active, certifications JSONB, created_at)
sessions (id UUID PK, user_id FK, refresh_token, expires_at)

-- Stations (physical robot setups)
stations (id UUID PK, name, description,
          station_type ['single_arm','bimanual'],
          hardware_config JSONB, gpu_info JSONB,
          status ['offline','idle','active','error'],
          last_heartbeat, current_operator_id FK, ip_address,
          public_key_ed25519 TEXT,         -- Ed25519 public key (base64)
          hardware_fingerprint TEXT,       -- SHA-256 of stable hardware IDs
          registered_at TIMESTAMPTZ)

-- Tasks (reusable templates)
tasks (id UUID PK, name, description,
       task_type ['data_collection','model_eval','dagger'],
       objects_list TEXT[], setup_notes, robot_config JSONB,
       model_id FK, eval_criteria JSONB,
       intervention_conditions JSONB, created_by FK)

-- Models (VLA checkpoints)
models (id UUID PK, name, version, checkpoint_path,
        model_type ['openpi','xvla','smolvla'],
        config JSONB, min_vram_mb, created_by FK)

-- Task Collections (batches assigned to operators)
task_collections (id UUID PK, task_id FK, name,
                  status ['draft','assigned','in_progress',
                          'paused','completed','cancelled'],
                  target_episodes, completed_episodes,
                  assigned_operator_id FK, assigned_station_id FK,
                  dataset_name, priority, target_trials,
                  completed_trials, due_date)

-- Episodes (individual recorded demonstrations)
episodes (id UUID PK, collection_id FK, station_id FK,
          operator_id FK, episode_index,
          status ['recording','finalizing','completed',
                  'discarded','flagged'],
          frame_count, duration_secs, task_description,
          dataset_path, parquet_path, video_paths JSONB,
          quality_score, review_notes)

-- Trials (model eval / DAgger results)
trials (id UUID PK, collection_id FK, episode_id FK,
        station_id FK, operator_id FK, model_id FK,
        trial_index, result ['success','failure','partial','error'],
        duration_secs, metrics JSONB,
        intervention_count, intervention_events JSONB, notes)

-- Station Events (heartbeat, status changes, errors)
station_events (id UUID PK, station_id FK, operator_id FK,
               event_type, payload JSONB, created_at)

-- Dataset Uploads (tracking transfer from stations to MinIO)
dataset_uploads (id UUID PK, episode_id FK, station_id FK,
                local_directory TEXT,           -- path on station disk
                s3_bucket TEXT,                 -- MinIO bucket name
                s3_prefix TEXT,                 -- "folder" key in S3
                status ['pending','uploading','completed','failed','verified'],
                total_bytes BIGINT,
                transferred_bytes BIGINT,       -- for progress tracking
                transfer_speed_bps BIGINT,      -- bytes/sec for ETA
                manifest JSONB,                 -- per-file manifest (see below)
                attempt_count INT DEFAULT 0,
                last_attempt_at TIMESTAMPTZ,
                last_progress_at TIMESTAMPTZ,   -- detect stalls (>5min = stalled)
                idempotency_key TEXT UNIQUE,     -- episode_id + s3_prefix
                error_message TEXT,
                started_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ)

-- Per-file manifest stored in dataset_uploads.manifest:
-- {
--   "files": [
--     {"relative_path": "data/chunk-000/episode_000042.parquet",
--      "size_bytes": 1048576, "sha256": "abc123...",
--      "s3_key": "pick_cup_001/data/chunk-000/episode_000042.parquet",
--      "s3_etag": "\"d41d8cd98f00b204e9800998ecf8427e\""},
--     {"relative_path": "videos/chunk-000/.../episode_000042.mp4",
--      "size_bytes": 5242880, "sha256": "def456...",
--      "s3_key": "...", "s3_etag": "..."}
--   ],
--   "total_files": 5,
--   "total_bytes": 12345678,
--   "computed_at": "2026-02-01T10:30:00Z",
--   "station_id": "...",
--   "recorder_git_sha": "abc123"
-- }
```

### Station Status & Data Flow Model

```
Station (local disk)                       MinIO (S3 staging)
  datasets/                                  s3://teleop-staging/
    pick_cup_001/                              pick_cup_001/
      meta/info.json     --multipart-->         meta/info.json
      data/chunk-000/    --multipart-->         data/chunk-000/
      videos/chunk-000/  --multipart-->         videos/chunk-000/

Station heartbeats -> API -> Dashboard (real-time status grid)
Upload progress   -> API -> Dashboard (per-episode transfer + QC status)
QC Worker         -> API -> Dashboard (auto-QC results + proxy videos)
```

Each station reports via heartbeat every 5 seconds:
- `teleop_status`: enabled, synced, tracking error
- `recording_status`: is_recording, episode_index, frame_count, duration
- `disk_usage`: total/used/free on dataset partition
- `upload_queue`: pending uploads count, current transfer speed
- `gpu_status`: utilization %, VRAM used (if applicable)

---

## Directory Structure

```
teleop-manager-yam/
  dora/                          # EXISTING - Dora dataflow operators
    dataflows/
      test_full_stack.yaml             # smoke test (dummy nodes, no hardware)
      generated/                       # dynamically generated by station app
    schemas/
      ipc_protocol.py                  # NEW Phase 0 -- IPC message Pydantic models
      ipc_protocol.schema.json         # NEW Phase 0 -- golden JSON Schema (generated)
      types.py                         # existing -- Arrow data schemas
    operators/python/
      leader_node.py                   # existing
      follower_node.py                 # existing
      teleop_controller.py             # existing (minor extensions Phase 6)
      recorder_node.py                 # existing (minor extensions Phase 3, 6)
      camera_node.py                   # existing
      control_node.py                  # existing (extend IPC: Phase 0, 3, 5, 6)
      dummy_robot.py                   # existing
      vla_inference_node.py            # NEW Phase 5
      dummy_camera_node.py             # NEW Phase 0
      dagger_controller.py             # NEW Phase 6
    operators/rust/teleop_recorder/    # existing
    tests/
      fixtures/ipc_messages/*.json     # NEW Phase 0 -- golden IPC payloads
      test_ipc_schema.py               # NEW Phase 0 -- CI schema drift test
      test_ipc_protocol.py             # NEW Phase 0 -- socket integration test (extend Phase 6)

  api/                               # NEW Phase 1 - Central API
    main.py
    config.py
    database.py
    models/                          # SQLAlchemy models
    schemas/                         # Pydantic schemas
    routers/                         # FastAPI routers
    services/                        # Business logic
    middleware/                      # Auth, station validation
    migrations/                     # Alembic migrations
    tests/

  station/                           # Phase 2 - Tauri Operator App (User-Scaffolded)
    # Stack: Tauri v2 + React 19 + TypeScript 5.8 + Vite 7 + Tailwind v4 + daisyUI v5 + Bun
    src-tauri/
      Cargo.toml                     # Tauri v2, tokio, ed25519-dalek, keyring, etc.
      tauri.conf.json                # Window 1280x800, CSP for data: images
      src/
        main.rs                      # Desktop entry point
        lib.rs                       # Module declarations + command registrations
        error.rs                     # thiserror error types
        state.rs                     # Shared app state (Arc<Mutex<...>>)
        ipc_protocol.rs              # Rust serde types matching Python protocol
        ipc_client.rs                # Unix socket client (dual framing + reconnect)
        station_identity.rs          # Ed25519 keypair + hardware fingerprint
        commands.rs                  # Tauri command handlers
        api_client.rs                # HTTP client for central API (Phase 3)
        s3_pusher.rs                 # S3 multipart upload (Phase 3)
    src/                             # React + TypeScript frontend (daisyUI v5)
      main.tsx                       # Entry point
      App.tsx                        # Root: drawer layout + theme provider
      App.css                        # Tailwind + daisyUI + custom pink themes
      types/
        ipc.ts                       # TypeScript types mirroring IPC protocol
      stores/
        doraStore.ts                 # Zustand store for IPC state + commands
      hooks/
        useDoraConnection.ts         # Tauri event subscriptions
        useCameraFrames.ts           # Zustand selectors for cameras
        useTheme.ts                  # Theme toggle (light/dark)
      components/
        layout/
          Navbar.tsx                 # daisyUI navbar + connection status
          Sidebar.tsx                # daisyUI menu for navigation
        teleop/
          CameraGrid.tsx             # Grid of CameraFeed cards
          CameraFeed.tsx             # daisyUI card with base64 JPEG
          StatusPanel.tsx            # daisyUI stats (connection, lease, recording)
          RecordingPanel.tsx         # Controls: start/stop/discard
          EStopButton.tsx            # Large btn-error emergency stop
          LeaseBanner.tsx            # daisyUI alert for read-only mode
        ui/
          ThemeToggle.tsx            # daisyUI swap for light/dark
          ConnectionIndicator.tsx    # daisyUI status dot
      pages/
        TeleopPage.tsx               # Main workspace layout
        LoginPage.tsx                # Auth (Phase 3)
        TaskQueuePage.tsx            # Assigned collections (Phase 3)
    package.json                     # React 19, daisyUI 5, tailwindcss 4, zustand
    vite.config.ts                   # Vite 7 + @tailwindcss/vite

  dashboard/                         # NEW Phase 4 - Manager Dashboard
    src/app/
      page.tsx                       # Dashboard overview
      login/page.tsx
      tasks/                         # Task template CRUD
      collections/                   # Collection management
      episodes/                      # Episode browser
      models/                        # Model registry
      stations/                      # Station monitoring
      operators/                     # Operator management
    src/components/
      StationGrid.tsx
      CollectionProgress.tsx
      EpisodeBrowser.tsx
      EvalChart.tsx
    src/lib/
      api-client.ts
      websocket.ts
```

---

## Phased Implementation

### Phase 0: Test Infrastructure & Simulation Foundation

**Goal:** Full-stack simulation so everything can be developed without physical arms. IPC protocol schema is the **first deliverable** -- it defines the contract that everything else builds on.

**Build:**
1. **`backend/dora/schemas/ipc_protocol.py`** -- Pydantic models defining every IPC message type (see Versioned IPC Protocol section). This is the single source of truth. Generate `ipc_protocol.schema.json` and commit as golden fixture.
2. **`backend/dora/tests/test_ipc_schema.py`** -- CI test that regenerates JSON schema from Pydantic models and diffs against the committed golden file. Fails if schema drifts without explicit update. Also validates round-trip serialization for every message type using golden fixture payloads (`backend/dora/tests/fixtures/ipc_messages/*.json`).
3. `dummy_camera_node.py` -- generates synthetic JPEG frames (colored rectangles with timestamp overlay, same output schema as `camera_node.py`)
4. `test_full_stack.yaml` -- bimanual dummy robots + teleop_controller + control_node + recorder_node (mock), all wired together
5. Socket test harness -- Python script that connects to the Unix socket and exercises the full IPC protocol, including **control lease acquisition** (see Control Leases below)

**Files:**
- `backend/dora/schemas/ipc_protocol.py` (new -- **first file written**)
- `backend/dora/schemas/ipc_protocol.schema.json` (new -- generated golden fixture)
- `backend/dora/tests/fixtures/ipc_messages/*.json` (new -- golden payloads per message type)
- `backend/dora/tests/test_ipc_schema.py` (new -- CI schema drift test)
- `backend/dora/operators/python/dummy_camera_node.py` (new)
- `backend/dora/dataflows/test_full_stack.yaml` (new)
- `backend/dora/tests/test_ipc_protocol.py` (new)

**Verification:**
```bash
# Schema CI check (should pass after any intentional change + fixture update)
pytest dora/tests/test_ipc_schema.py -v

# Full-stack simulation
dora start dora/dataflows/test_full_stack.yaml
python dora/tests/test_ipc_protocol.py
# Status messages flow, recording lifecycle works, cameras produce frames,
# control lease enforced (second client gets read-only access)
```

---

### Phase 1: Central API Foundation

**Goal:** Source-of-truth backend with auth, CRUD, station management, and station identity registration.

**Build:**
1. FastAPI project scaffold with async SQLAlchemy + Alembic migrations
2. PostgreSQL schema (all tables above)
3. JWT auth (login, refresh, role-based middleware)
4. Full CRUD: users, stations, tasks, task_collections, episodes, models, trials
5. **Station identity registration:**
   - `POST /api/v1/stations/register` -- station sends Ed25519 public key + hardware fingerprint
   - API issues a signed station certificate (JWT or similar) binding keypair to station ID
   - Future heartbeats are signed with station private key; API verifies signature
   - Key rotation via `POST /api/v1/stations/{id}/rotate-key`
   - For MVP: the station public key is registered on first connection and trusted-on-first-use (TOFU); admin can revoke/re-register
6. Station heartbeat endpoint (verified by station signature)
7. WebSocket endpoint for real-time updates (outbox pattern, see Architectural Hardening)
8. Sync queue endpoint for offline station recovery

**Key endpoints:**
```
POST   /api/v1/auth/login
POST   /api/v1/auth/refresh
GET    /api/v1/auth/me

GET/POST       /api/v1/tasks
GET/PATCH      /api/v1/tasks/{id}
GET/POST       /api/v1/collections
GET/PATCH      /api/v1/collections/{id}
GET            /api/v1/my/collections          # operator's assigned work
GET/POST       /api/v1/episodes
GET/PATCH      /api/v1/episodes/{id}
GET/POST       /api/v1/stations
POST           /api/v1/stations/register           # Ed25519 key + fingerprint
POST           /api/v1/stations/{id}/rotate-key    # key rotation
POST           /api/v1/stations/{id}/heartbeat     # signed by station key
POST           /api/v1/stations/{id}/events
GET/POST       /api/v1/models
GET/POST       /api/v1/trials
POST           /api/v1/sync/push              # offline batch sync
WS             /api/v1/ws                     # real-time subscriptions
GET            /api/v1/dashboard/overview
```

**Auth model (dual auth for operator stations):**
- `Authorization: Bearer <operator_jwt>` -- who is operating
- `X-Station-Signature: <ed25519_signature>` -- proves which station (signed request body)
- Station public key registered via TOFU on first connection (see Station Identity)

**Verification:**
```bash
cd api && pytest tests/ -v
# Create task -> assign collection -> record episodes -> verify progress
# Pure HTTP tests, no Dora dependency
```

---

### Phase 2: Tauri Operator App -- Core Shell

**Goal:** Desktop app that connects to Dora via Unix socket, shows cameras and controls. Generates station identity on first launch.

**Stack (User-Scaffolded):**
- Tauri v2 + React 19 + TypeScript 5.8 + Vite 7
- Tailwind CSS v4 (CSS-first `@import`) + daisyUI v5 (`@plugin "daisyui"`)
- Zustand for state management, Bun package manager

**Build:**
1. **IPC Protocol Step 0 (Smoke Test):** Verify dual wire format before building full client:
   - Outbound (client→server): newline-delimited JSON (`json + "\n"`)
   - Inbound (server→client): 4-byte big-endian length prefix + JSON body
   - Verify via Python snippet or `netcat` against running `control_node.py`

2. **Station identity (`station_identity.rs`):**
   - On first launch: generate Ed25519 keypair using `ed25519-dalek` crate
   - Compute hardware fingerprint (SHA-256 of: machine-id + MAC addresses + disk serial)
   - Store private key in OS keychain (via `keyring` crate) or encrypted local file
   - On first API connection: register public key + fingerprint via `POST /api/v1/stations/register`
   - Sign all subsequent API requests with station private key

3. **`ipc_client.rs`** -- Unix socket client implementing the dual protocol:
   - `try_decode_frame(&mut BytesMut) -> Option<IpcMessage>` for length-prefixed inbound
   - `tokio::select!` multiplexing socket reads + command channel
   - Auto-reconnect with exponential backoff (1s → 30s max)
   - Request/response correlation via `HashMap<String, oneshot::Sender>`
   - On connect: **acquire control lease**

4. **Tauri commands:** `connect_dora`, `enable_teleop`, `emergency_stop`, `get_status`, `start_recording`, `stop_recording`, `discard_recording`, `acquire_lease`, `release_lease`, `get_camera_frames`

5. **Event streaming:** Camera frames cached in Rust (overwrite per camera), lightweight `dora:camera_update` event notifies frontend of generation changes. Frontend pulls frames via `get_camera_frames` command.

6. **daisyUI Theme Configuration** (`App.css`):
   ```css
   @import "tailwindcss";
   @plugin "daisyui" {
     themes: teleop-light --default, teleop-dark --prefersdark;
   }

   /* Custom pink light theme */
   @plugin "daisyui/theme" {
     name: "teleop-light";
     default: true;
     color-scheme: light;
     --color-primary: oklch(65% 0.25 350);        /* Pink */
     --color-base-100: oklch(98% 0.01 350);
     --color-base-200: oklch(95% 0.02 350);
     --color-base-content: oklch(25% 0.02 350);
     /* ... full theme colors ... */
   }

   /* Custom pink dark theme */
   @plugin "daisyui/theme" {
     name: "teleop-dark";
     prefersdark: true;
     color-scheme: dark;
     --color-primary: oklch(70% 0.25 350);
     --color-base-100: oklch(20% 0.03 350);
     --color-base-content: oklch(92% 0.02 350);
     /* ... full theme colors ... */
   }
   ```

7. **Core UI with daisyUI components:**

   | UI Element | daisyUI Component | Usage |
   |------------|-------------------|-------|
   | Layout | `drawer lg:drawer-open` | Responsive sidebar |
   | Navbar | `navbar bg-base-200` | Top bar + connection status |
   | Sidebar | `menu bg-base-200` | Navigation menu |
   | Camera cards | `card card-border` | Base64 JPEG display |
   | Status panel | `stats stats-vertical` | Connection, lease, recording |
   | Buttons | `btn btn-primary`, `btn btn-error btn-lg` | Actions, E-stop |
   | Toggle | `toggle toggle-primary` | Teleop on/off |
   | Alerts | `alert alert-warning` | Lease denied banner |
   | Status dots | `status status-success/warning/error` | Connection indicator |
   | Loading | `loading loading-spinner` | Connecting state |

**Integration:** The Tauri app is another client on the existing Unix socket at `/tmp/dora_teleop_control.sock`. The `ControlServer` in `control_node.py` already supports multiple clients. No Dora operator changes needed.

**Verification:**
```bash
# Terminal 1:
dora start dora/dataflows/test_full_stack.yaml

# Terminal 2:
cd station && cargo tauri dev

# Verify:
# 1. App connects to socket, lease acquired
# 2. Pink theme applied (light by default, dark on OS preference)
# 3. Camera feeds render in card grid (dummy 640x480 JPEG)
# 4. Status panel shows connection/lease/teleop state
# 5. Recording start/stop/discard works (ack from control_node)
# 6. Second instance shows READ-ONLY alert banner (lease denied)
# 7. Kill dora → reconnect with backoff → auto-reconnect on restart
# 8. Theme toggle switches light↔dark with animation
```

---

### Phase 3: Data Collection Workflow (End-to-End)

**Goal:** Manager creates task, assigns to operator, operator records episodes, progress tracked.

**Build:**
1. **Tauri API integration:**
   - `api_client.rs` -- HTTP client with JWT auth + Ed25519 station signatures + offline SQLite queue
   - Login page, task queue page
   - On login: authenticate operator, sign requests with station key, fetch assigned collections
   - On recording complete: push episode metadata + per-file manifest to API
   - Background heartbeat (every 5s, signed)
   - Offline queue: SQLite stores pending uploads, syncs when online

2. **IPC protocol extension** (in `control_node.py`):
   ```json
   {"type": "set_task_context", "task_id": "uuid", "dataset_name": "...",
    "task_description": "...", "target_episodes": 50, "cameras": [...]}
   ```

3. **Task-driven recording UI:**
   - `TaskQueuePage` -- assigned collections from API
   - `TaskContext` -- task description, objects, setup instructions
   - `DataCollectionView` -- episode counter (12/50), one-click record
   - `EpisodeHistory` -- list of recorded episodes

4. **S3 dataset upload to MinIO** (background service in Tauri):
   - `s3_pusher.rs` -- background Tokio task using `aws-sdk-s3` crate (MinIO-compatible)
   - **Upload trigger:** After each episode finalizes, queue S3 multipart upload
   - **Multipart upload:** 5-10MB chunks uploaded in parallel; MD5 per chunk (S3 protocol)
   - **Progress:** Emits Tauri events for operator progress bar
   - **Queue:** Persisted in local SQLite (survives app restart)
   - **On completion:** Notifies API, which enqueues QC job via Redis
   - **Auto-retry:** Exponential backoff on failure

   Per-episode upload flow:
   ```
   Episode finalized on station disk
     -> Tauri queues upload in local SQLite
     -> POST /api/v1/dataset-uploads (status: pending, s3_bucket, s3_prefix)
     -> S3 CreateMultipartUpload -> UploadPart (parallel) -> CompleteMultipartUpload
     -> Progress: PATCH /api/v1/dataset-uploads/{id} (transferred_bytes)
     -> Complete: API enqueues QC job via Redis
     -> QC worker: auto-check parquet/video alignment, generate .webm proxy
     -> Dashboard shows QC status (auto_passed / flagged / pending_review)
   ```

   **API endpoints for upload + QC:**
   ```
   POST   /api/v1/dataset-uploads              # register upload job
   PATCH  /api/v1/dataset-uploads/{id}         # update progress/status
   GET    /api/v1/dataset-uploads?station_id=X  # list uploads for station
   GET    /api/v1/dataset-uploads/summary       # aggregate counts
   GET    /api/v1/qc/queue                      # pending QC reviews for managers
   PATCH  /api/v1/qc/{id}                       # approve/reject episode
   GET    /api/v1/episodes/{id}/proxy-url       # presigned URL for .webm preview
   GET    /api/v1/episodes/{id}/video-url       # presigned URL for full video
   ```

**Data flow:**
```
API (assignment) -> Tauri (set_task_context) -> control_node (pre-fill params)
Record click -> control_node -> recorder_node (starts episode)
Save click -> recorder_node (finalizes) -> control_node -> Tauri -> API (metadata)
                                                        -> NAS uploader (queues transfer)
```

**Verification:**
```bash
# Start API + simulated dataflow + Tauri app
# Login as operator, see assigned task, record 3 episodes
# Verify API shows progress updated
# Kill API, record 2 more, restart API, verify offline sync works
# Configure NAS path (or use a local test directory as mock NAS)
# Verify episodes appear in NAS directory after recording
# Verify checksums match, API shows upload status as 'verified'
# Verify dashboard shows per-episode upload status
```

---

### Phase 4: Manager Dashboard (MVP)

**Goal:** Web interface for task creation, work assignment, progress monitoring, station status, and dataset upload tracking.

**Build:**
1. Next.js project with TypeScript, Tailwind, Shadcn/ui
2. Pages:
   - **Dashboard** -- station grid with live status, facility-wide stats, alert feed
   - **Tasks** -- CRUD for task templates (data collection, model eval, DAgger)
   - **Collections** -- create batches, assign operators/stations, progress charts
   - **Episodes** -- browse, filter by status/operator/date, upload status
   - **Stations** -- detailed station monitoring (see below)
   - **Operators** -- productivity stats
   - **Data Management** -- NAS upload status, dataset aggregation overview
3. WebSocket for live station updates
4. TanStack Query for server state, Zustand for client state

**Station monitoring detail (`/stations` and `/stations/{id}`):**

The station list page shows a grid of cards, each displaying:
```
┌─────────────────────────────────────────┐
│ Station-01           [● ACTIVE]         │
│ Operator: Jane D.    Bimanual           │
│ Task: Pick red cup   [12/50 episodes]   │
│ Recording: ● REC  00:23  frame 690     │
│ Disk: 234 GB free / 1 TB               │
│ Uploads: 10 done, 2 pending            │
│ Last heartbeat: 3s ago                  │
└─────────────────────────────────────────┘
```

Station detail page (`/stations/{id}`) shows:
- **Live status panel:** teleop enabled/disabled, recording state, current episode
- **Disk usage:** bar chart of used/free space, warning at 90%
- **Upload queue:** table of pending/in-progress/completed uploads with progress bars
- **Event log:** scrolling feed of station events (recording start/stop, errors, operator login/logout)
- **Hardware config:** arm type, cameras, CAN channels, GPU info
- **Historical stats:** episodes recorded per day, average episode duration, uptime

**QC Command Center (`/qc`):**
- **Review queue:** Card/list view with proxy video (.webm) + telemetry side-by-side
- **Presigned URLs:** Videos stream directly from MinIO to browser (no API memory cost)
- **Auto-QC badges:** Green (auto_passed), Yellow (flagged), Red (rejected)
- **Bulk approve/reject:** Select multiple episodes, approve or reject with notes

**Data management page (`/data`):**
- **MinIO staging overview:** total datasets, episodes, storage used
- **Upload status table:** all pending/active transfers across all stations with progress bars
- **Per-dataset view:** episodes on station only vs. staged vs. QC passed vs. approved
- **Bulk actions:** retry failed uploads, re-run QC, move approved datasets to training store
- **Storage alerts:** MinIO capacity warnings, stalled uploads

**Note:** Can be developed in parallel with Phases 2-3 (only needs API from Phase 1).

**Verification:**
```bash
cd api && python scripts/seed_test_data.py
cd dashboard && npm run dev
# Dashboard shows stations, CRUD works, real-time updates work
```

---

### Phase 5: VLA Inference + Model Evaluation

**Goal:** Run VLA models for autonomous evaluation. Auto-disable without GPU.

**Build:**
1. **`vla_inference_node.py`** -- new Dora operator:
   - Reads camera frames + robot state, runs inference, publishes actions
   - Model adapter pattern: `OpenPiAdapter`, `XvlaAdapter`, `SmolVlaAdapter`, `DummyVlaAdapter`
   - GPU check on startup: no GPU = disabled mode

2. **GPU detection** in Tauri (`gpu_detect.rs`):
   - `nvidia-smi` output parsing
   - Capability tiers: No GPU = VLA disabled, 8-12GB = SmolVLA, 12-24GB = +OpenPi, 24GB+ = all
   - UI hides eval/DAgger pages when insufficient

3. **IPC protocol extensions:**
   ```json
   {"type": "load_model", "model_type": "openpi", "model_path": "..."}
   {"type": "start_inference"}
   {"type": "stop_inference"}
   {"type": "set_control_mode", "mode": "teleop|policy|dagger"}
   {"type": "start_trial", "trial_index": 3}
   {"type": "end_trial", "success": true, "notes": "..."}
   ```

4. **Eval UI:** Model selector, trial counter, success/failure buttons, inference stats

5. **Dashboard:** Model registry, trial results, success rate charts

**Verification:**
```bash
dora start dora/dataflows/test_vla.yaml  # dummy VLA, no GPU needed
cd station && cargo tauri dev
# Dummy model loads, inference produces actions, trial lifecycle works
# On no-GPU machine, eval features disabled in UI
```

---

### Phase 6: DAgger (Dataset Aggregation) Workflow

**Goal:** Interactive imitation learning where the policy runs autonomously and the system **automatically triggers human intervention** when it detects the policy is uncertain or likely to fail, while also allowing manual operator override at any time.

#### DAgger Background

DAgger (Ross et al. 2011) addresses compounding error in behavioral cloning. A small per-step error epsilon accumulates to O(T^2 * epsilon) over horizon T. The solution: iteratively collect data in the states the *learned policy* actually visits, label them with expert corrections, aggregate all data, and retrain.

The critical design question is **how intervention is triggered**. Research has produced several approaches:

| Approach | Gating | Trigger | Reference |
|----------|--------|---------|-----------|
| **HG-DAgger** | Human-gated | Operator watches and manually takes over | Kelly et al. 2018 |
| **EnsembleDAgger** | Robot-gated | Ensemble action variance exceeds threshold | Menda et al. 2019 |
| **ThriftyDAgger** | Robot-gated | Ensemble novelty OR learned risk Q-function, with auto-calibrated budget | Hoque et al. 2022 |
| **Diff-DAgger** | Robot-gated | Diffusion policy training loss at generated action | Lee et al. 2024 |
| **SafeDAgger** | Robot-gated | Learned classifier predicts action divergence from expert | Zhang & Cho 2017 |

Our system implements **robot-gated intervention** (ThriftyDAgger/Diff-DAgger style) with **human override** as fallback.

#### What to Build

**1. `dagger_controller.py`** -- new Dora operator (core DAgger logic):

State machine:
```
POLICY_ACTIVE           -- VLA drives robot, uncertainty monitored each timestep
INTERVENTION_REQUESTED  -- automated trigger fired, alerting operator (robot continues)
OPERATOR_INTERVENING    -- human has taken control via leader arm
TRANSITION_TO_POLICY    -- blending back from human to policy after release
```

**2. `uncertainty_estimator.py`** -- new Dora operator (intervention trigger computation):

Two automated intervention triggers (inspired by ThriftyDAgger):

| Trigger | Signal | Computation |
|---------|--------|-------------|
| **Novelty** | Ensemble action variance | Run K ensemble members on current observation, compute variance across predicted actions. High variance = state far from training data. |
| **Risk** | Task success Q-function | Learned estimator of P(task_success \| current_state, current_policy). Low probability = high risk of failure. |

**Threshold auto-calibration** (ThriftyDAgger's quantile approach):
- Manager specifies a **desired intervention rate** (e.g., 5% of timesteps) when configuring the DAgger task
- System maintains a rolling buffer of novelty/risk scores from recent timesteps
- Thresholds are set at the quantile that yields the target intervention frequency
- No manual threshold tuning -- the system self-calibrates online

**Phased implementation:**

*Phase 6a (initial -- no ensemble needed):*
- Use the VLA model's own confidence signal as uncertainty proxy:
  - Diffusion policies: diffusion training loss at the generated action (Diff-DAgger)
  - Transformer policies: output entropy or action head variance
  - Fallback: action magnitude / rate-of-change as simple proxy
- Conservative initial threshold, then auto-calibrate from rolling buffer
- The `DummyVlaAdapter` generates fake uncertainty scores for testing

*Phase 6b (full -- when ensemble training infra is ready):*
- Train K=5 policy ensemble on bootstrapped data subsets
- Compute per-timestep action variance across ensemble
- Optionally train Q-function for task success risk estimation

**3. Intervention flow (step by step):**

```
1. POLICY RUNNING:
   VLA inference -> action -> dagger_controller -> follower
   Each timestep: uncertainty_estimator computes novelty + risk scores
   Scores logged to rolling buffer for threshold calibration
   Scores streamed to UI gauges

2. AUTOMATED TRIGGER FIRES:
   IF novelty > novelty_threshold OR risk > risk_threshold:
     State -> INTERVENTION_REQUESTED
     Alert to operator: visual flash + audio cue in Tauri UI
     Robot CONTINUES executing policy (does not hard-stop)
     Operator has configurable window (~2s) to take over
     If no response: optionally pause robot (configurable per-task)

3. OPERATOR TAKES CONTROL:
   Operator grabs leader arm OR presses yellow button OR clicks UI
   State -> OPERATOR_INTERVENING
   teleop_controller syncs follower to leader (velocity-limited, ~46 deg/s)
   Operator guides robot through difficult region
   Recording labels: control_source=1, intervention_id increments

4. OPERATOR RELEASES:
   Operator presses white button or clicks "Release" in UI
   State -> TRANSITION_TO_POLICY
   5-10 step linear interpolation: last human command -> first policy command
   State -> POLICY_ACTIVE
   Recording labels: control_source=0

MANUAL OVERRIDE: Operator can intervene at ANY time via yellow button
or UI, bypassing automated triggers. This is critical for safety.
```

**4. Extended recording schema** -- per-timestep DAgger metadata in Parquet:

| Column | Type | Description |
|--------|------|-------------|
| `control_source` | int8 | 0=policy, 1=human_intervention |
| `intervention_id` | int32 | Monotonic counter per intervention segment (0 during policy) |
| `novelty_score` | float32 | Uncertainty/novelty metric at this timestep |
| `risk_score` | float32 | Task success risk metric at this timestep |
| `pre_intervention` | bool | True for ~15 timesteps before each intervention start |

The `pre_intervention` flag (inspired by Sirius, Liu et al. 2023) marks the ~2 second window before the operator intervened. These timesteps represent states where the policy was about to fail and serve as negative training signal.

**5. Data weighting for retraining** (IWR + Sirius approach):

The recorded DAgger data is segmented into three pools:
- **Policy segments** -- timesteps where control_source=0 and pre_intervention=false
- **Pre-intervention segments** -- timesteps where pre_intervention=true (~15 steps before each intervention)
- **Intervention segments** -- timesteps where control_source=1

During retraining:
- Equal-size batches sampled from policy and intervention pools (IWR approach -- heavily upweights intervention data relative to its natural frequency)
- Pre-intervention segments optionally downweighted or used as negative examples
- The `intervention_id` column enables clean per-segment grouping

**6. DAgger IPC commands:**
```json
// Configure DAgger session
{"type": "configure_dagger",
 "intervention_budget": 0.05,
 "uncertainty_source": "diffusion_loss",
 "alert_timeout_ms": 2000,
 "pause_on_no_response": false}

// System -> UI: automated trigger alert
{"type": "intervention_requested",
 "reason": "high_novelty",
 "novelty_score": 0.85, "risk_score": 0.3}

// Manual or automated intervention start
{"type": "dagger_intervene", "trigger": "automated|manual"}

// Release back to policy
{"type": "dagger_release"}

// Status (polled at ~5Hz)
{"type": "get_dagger_status"}
// Response:
// {"mode": "policy_active", "intervention_count": 3,
//  "total_steps": 500, "intervention_ratio": 0.12,
//  "current_novelty": 0.23, "current_risk": 0.15,
//  "novelty_threshold": 0.65, "risk_threshold": 0.70,
//  "budget_target": 0.05}
```

**7. DAgger UI in Tauri (`DaggerPage.tsx`):**

```
+------------------------------------------------------------------+
| [Task: "Pick red cup"]  [Budget: 5%]  [Uncertainty: diffusion]   |
+------------------------------------------------------------------+
|                    |                                               |
|   Camera Grid     |   DAgger Status                              |
|   (2x2)           |   Mode: POLICY ACTIVE [green]                |
|                    |                                               |
|   [wrist_L]       |   Novelty:  ████░░░░ 0.23  (thresh: 0.65)   |
|   [wrist_R]       |   Risk:     ██░░░░░░ 0.15  (thresh: 0.70)   |
|   [env1] [env2]   |                                               |
|                    |   Interventions: 3                           |
|                    |   Ratio: 12% (target: 5%)                    |
|                    |   Steps: 500                                  |
|                    |                                               |
|                    |   [ TAKE OVER ] (or yellow button)           |
|                    |   [  E-STOP   ]                              |
+------------------------------------------------------------------+
| Timeline: ▓▓░░░░░░░▓░░░░░░▓▓░░░░░░░░░░░                         |
| green=policy, orange=intervention, ▲=auto-trigger                |
+------------------------------------------------------------------+
```

When `INTERVENTION_REQUESTED`: panel flashes orange, audio alert, "TAKE OVER" button pulses.
When `OPERATOR_INTERVENING`: panel solid orange, shows "RELEASE" button, live tracking error.

**8. Physical buttons:**
- **Yellow button** on leader arm = manual intervene at any time
- **White button** = release control back to policy

**9. Dashboard DAgger analytics:**
- **Intervention timeline** -- per-episode bar showing policy/intervention segments with trigger markers
- **Uncertainty heatmap** -- novelty and risk scores over episode time with threshold overlay
- **Convergence curve** -- intervention ratio over successive DAgger iterations (should decrease)
- **Failure mode clustering** -- group interventions by task phase to identify systematic weaknesses
- **Budget adherence** -- actual intervention rate vs. configured budget over time

**Files to create/modify:**
- `backend/dora/operators/python/dagger_controller.py` (new -- core DAgger state machine + muxing)
- `backend/dora/operators/python/uncertainty_estimator.py` (new -- novelty/risk computation)
- `backend/dora/dataflows/test_dagger.yaml` (new)
- `backend/dora/operators/rust/teleop_recorder/src/parquet_writer.rs` -- add DAgger columns
- `backend/dora/operators/python/control_node.py` -- add DAgger IPC commands
- `frontend/station/src/pages/DaggerPage.tsx` (new)
- `frontend/station/src/components/UncertaintyGauge.tsx` (new)
- `frontend/station/src/components/InterventionTimeline.tsx` (new)
- `backend/api/routers/dagger.py` (new -- DAgger analytics endpoints)
- `backend/dora/schemas/types.py` -- add DAgger status/control schemas

**Verification:**
```bash
# Phase 6a: Simple uncertainty proxy (no ensemble, no GPU needed)
dora start dora/dataflows/test_dagger.yaml  # dummy VLA with fake uncertainty
cd station && cargo tauri dev

# Verify:
# 1. Dummy VLA drives followers autonomously
# 2. Fake uncertainty scores render in UI gauges (novelty + risk bars)
# 3. When dummy score crosses threshold -> UI flashes alert + audio
# 4. Operator clicks "Take Over" -> leader arm drives followers
# 5. Operator clicks "Release" -> 5-10 step blend -> policy resumes
# 6. Parquet contains: control_source, intervention_id, novelty_score, risk_score
# 7. pre_intervention=true on ~15 timesteps before each intervention
# 8. Budget auto-calibration: adjust threshold based on rolling buffer
# 9. API receives trial data with intervention events + timestamps
# 10. Dashboard shows timeline, convergence curve, budget adherence

# Phase 6b: Full ensemble (requires GPU + multiple trained models)
# Train 5-member ensemble, verify action variance as novelty signal
# Verify threshold auto-calibration converges to 5% intervention rate
```

---

### Phase 7: Dataflow Orchestration & Polish

**Goal:** Dynamic dataflow management, multi-station operations, production polish.

**Build:**
1. **Dataflow templates** (Jinja2) -- generate YAML from station config + task type
2. **Dora lifecycle manager** (Tauri) -- start/stop dataflows from the app
3. **Multi-station coordination** -- one operator per station, heartbeat-based recovery
4. **Episode video preview** in dashboard -- proxy or thumbnail generation
5. **Dataset export** -- aggregate metadata, optional shared storage upload

---

## Phase Dependency Graph

```
Phase 0: Test Infrastructure ────────────────────────────────┐
    |                                                         |
Phase 1: Central API ────────────────────────────────────────┤
    |                    \                                    |
Phase 2: Tauri Core       Phase 4: Dashboard (parallel)      |
    |                         |                               |
Phase 3: Data Collection ────+── (integrate with live data)  |
    |                                                         |
Phase 5: VLA + Model Eval ──────────────────────────────────┤
    |                                                         |
Phase 6: DAgger ────────────────────────────────────────────┤
    |                                                         |
Phase 7: Orchestration & Polish ────────────────────────────┘
```

**Parallel opportunities:**
- Phase 4 (dashboard) starts after Phase 1, runs parallel to Phases 2-3
- Phase 5 (VLA node) can be prototyped standalone during Phases 2-3

---

## Key Design Decisions

1. **Unix socket IPC preserved** -- existing `control_node.py` protocol works; new features are additive command types
2. **API stores metadata only** -- dataset files (Parquet, H.264) stay on station disks; API tracks paths
3. **Client-generated UUIDs** -- enables idempotent retries and offline-first operation
4. **Offline-first operator stations** -- local SQLite queue; robot control works without connectivity
5. **LeRobot v2.1 format preserved** -- Rust recorder writes standard datasets; ML pipelines work unchanged
6. **VLA as Dora node** -- standard operator receiving camera frames via Arrow channels; add/remove by editing YAML
7. **Control muxing in control_node** -- single point deciding which action source drives the robot
8. **Event-first station state** -- station_events is the primary input; stations table is a derived snapshot (see Architectural Hardening below)
9. **DAgger defaults to safe** -- pause/hold on trigger unless explicitly configured to continue (see DAgger Safety below)
10. **Control leases** -- single-writer semantics on IPC; only one client can send mutating commands at a time
11. **Per-file manifests** -- uploads track individual file hashes, not a single dataset checksum
12. **CI-enforced IPC schema** -- golden JSON fixtures committed to repo; CI fails on drift

---

## Architectural Hardening

These cross-cutting concerns apply across all phases and should be addressed from Phase 0 onward.

### 1. Outbox pattern for real-time (swappable backend)

PostgreSQL LISTEN/NOTIFY has payload limits, no durability, no replay. Use the **outbox pattern** for a clean seam:

```
Transaction: INSERT station_events + INSERT outbox_events (same tx)
Relay: polls outbox -> publishes to NOTIFY (MVP) / Redis Streams / NATS (later)
WebSocket server: receives signal -> queries DB for fresh state -> pushes to clients
```

- Phase 1-4: relay uses LISTEN/NOTIFY (simplest, fine for MVP)
- Later: swap relay to Redis pub/sub or NATS without touching WebSocket contract
- The outbox row guarantees no event is lost even if NOTIFY drops
- WebSocket server always queries DB for truth (never trusts payload)

The **control-plane contract** between stations and API is strictly metadata + orchestration:
- Heartbeats, events, assignment fetch, upload bookkeeping, presigned URLs, remote orchestration
- Nothing high-rate: cameras, robot state, policy loops, recording stay local on the station

### 2. Event-first station state

Station reporting is **append-only events** as primary input:

```
station_events (append-only)  -->  stations (derived snapshot, updated transactionally)
```

- Heartbeat endpoint writes a small `station_events` row + updates `stations.last_heartbeat` and `stations.status`
- Rich payloads (full teleop_status, recording_status, disk_usage) are written to `station_events` only when **materially changed** or at reduced cadence (every 30-60s), not every heartbeat
- The `stations` table is always a derived snapshot that can be rebuilt from events
- Benefits: full auditability, replayability, easy debugging of "what happened at 3am"

### 3. Heartbeat payload optimization

- **Every 5s:** small heartbeat -- `stations.last_heartbeat` update, `station_events` row with just `{event_type: "heartbeat"}`
- **Every 30-60s or on material change:** full status snapshot -- teleop_status, recording_status, disk_usage, upload_queue, gpu_status
- **On-demand streaming:** high-rate counters (frame count, inference Hz) streamed to dashboard ONLY when a manager is actively viewing that station's detail page (via WebSocket subscription)

### 4. MinIO staging + S3 upload pipeline (replaces NAS)

Instead of NFS/SMB mounts (which cause frozen mounts, kernel lockups, IOPS contention), use **MinIO** (self-hosted S3) as a staging area with a proper QC pipeline.

**Why MinIO over NAS:**
- No "frozen mount" risk -- if network goes down, Tauri just pauses the upload
- S3 multipart uploads include MD5 per chunk -- mathematical data integrity
- 10 stations can push at max speed simultaneously (MinIO load-balances)
- Presigned URLs let the dashboard stream video directly from storage (no API proxy)
- Clean "staging -> approved -> training" lifecycle

**Architecture:**

```
Station (local disk)     MinIO (S3 staging)      QC Worker         Training Cluster
  episode files   --->   s3://teleop-staging/  --->  auto-QC  --->  s3://teleop-approved/
  (multipart upload)     bucket/dataset/ep_042/   (ffmpeg proxy,    (or cloud storage)
                                                   parquet/video
                                                   alignment check)
```

**Tauri S3 Pusher (`s3_pusher.rs`):**

```rust
// Uses aws-sdk-s3 crate (works with MinIO via endpoint override)
struct S3Pusher {
    client: aws_sdk_s3::Client,
    bucket: String,
    local_watch_dir: PathBuf,
    upload_queue: Arc<Mutex<VecDeque<UploadJob>>>,
}

impl S3Pusher {
    // 1. Watchdog: monitors local recording directory for finalized episodes
    // 2. Manifest: walks episode directory, computes per-file SHA-256, builds manifest JSONB
    // 3. Register: POST manifest to API (dataset_uploads row with full file list + hashes)
    // 4. Multipart upload: 5-10MB chunks per file, parallel across files
    //    - CreateMultipartUpload -> UploadPart (parallel) -> CompleteMultipartUpload
    //    - S3 ETag (MD5 per part) provides transport-level integrity
    // 5. Verify: after upload, compare S3 ETags against manifest
    // 6. Progress: emits Tauri events for operator progress bar (per-file + aggregate)
    // 7. Finalize: PATCH API with completion status; API enqueues QC job

    async fn build_manifest(&self, episode_dir: &Path) -> Result<EpisodeManifest>;
    async fn upload_episode(&self, episode: &EpisodeFiles, manifest: &EpisodeManifest) -> Result<UploadResult>;
    async fn upload_file(&self, local_path: &Path, s3_key: &str) -> Result<FileUploadResult>;
}
```

**S3 key structure:**
```
s3://teleop-staging/
  {dataset_name}/
    meta/info.json
    meta/episodes.jsonl
    data/chunk-000/episode_000042.parquet
    videos/chunk-000/observation/images/wrist_left/episode_000042.mp4
    videos/chunk-000/observation/images/wrist_right/episode_000042.mp4
    ...
```

**QC Worker (Python service, triggered by Redis queue):**

When API receives upload completion notification, it enqueues a QC job:

```python
# qc_worker.py -- runs as separate service or FastAPI background task
# IDEMPOTENT: safe to re-run (checks qc_results.status before proceeding)
async def run_qc(episode_id: str, s3_prefix: str):
    # 0. Idempotency check: skip if already processed (unless force=True)
    existing = await get_qc_result(episode_id)
    if existing and existing.status != "pending":
        return existing

    # 1. Manifest verification: compare per-file SHA-256 from upload manifest
    #    against actual S3 objects (HEAD + ETag). Catches bit-rot or partial uploads.
    manifest = await get_upload_manifest(episode_id)
    manifest_ok = await verify_manifest_against_s3(manifest, s3_prefix)

    # 2. Extract metadata: read first/last rows of Parquet from S3
    parquet_meta = await read_parquet_metadata(s3_prefix)

    # 3. Generate video proxy: ffmpeg to create low-bitrate .webm preview
    await generate_video_proxy(s3_prefix, output_key=f"{s3_prefix}/proxy.webm")

    # 4. Auto-QC checks:
    #    - Per-file hash verification (from manifest)
    #    - Frame count in video matches row count in Parquet
    #    - Check for "frozen" frames (camera sensor errors)
    #    - Verify Hz consistency (detect dropped frames)
    #    - Parquet/video timestamp alignment
    qc_result = await run_auto_checks(parquet_meta, s3_prefix, manifest_ok)

    # 5. Update DB: mark episode QC status
    await update_qc_result(episode_id, qc_result)
```

**Updated `dataset_uploads` schema** (see Database Schema section for full definition including per-file manifest JSONB).

**QC Results:**
```sql
qc_results (id UUID PK, episode_id FK,
            status ['pending','auto_passed','flagged','rejected','approved'],
            manifest_verified BOOLEAN,       -- all per-file hashes match S3
            hz_variance FLOAT,               -- check for dropped frames
            dropped_frames INT,
            alignment_score FLOAT,           -- parquet/video sync check
            frozen_frame_count INT,          -- camera sensor error detection
            proxy_video_key TEXT,            -- S3 key for .webm preview
            reviewer_id FK,                  -- human who approved/rejected
            notes TEXT,
            auto_checked_at TIMESTAMPTZ,
            reviewed_at TIMESTAMPTZ)
```

**Dashboard QC Command Center:**
- **Review Queue:** List or card view where managers see proxy video + telemetry side-by-side
- **Presigned URLs:** Dashboard generates S3 presigned URLs from MinIO -- video streams directly from storage to browser (no API memory cost)
- **Auto-QC badges:** Green (auto_passed), Yellow (flagged for review), Red (rejected)
- **Bulk approve/reject:** Select multiple episodes, approve or reject with notes

**Deployment:**
- MinIO runs on a machine with large RAID array (the "Landing Zone")
- Once a dataset has enough approved episodes, a script moves it from `teleop-staging` to `teleop-approved` (or pushes to cloud)
- This keeps the staging bucket lean and fast

### 5. Station identity (Ed25519 -- from Phase 1)

Station identity is **not deferred** -- it ships in Phase 1 (API) and Phase 2 (Tauri):

- **Phase 2 (Tauri):** On first launch, generate Ed25519 keypair (`ed25519-dalek`). Compute hardware fingerprint (SHA-256 of machine-id + MAC + disk serial). Store private key in OS keychain or encrypted local file.
- **Phase 1 (API):** `POST /api/v1/stations/register` accepts public key + fingerprint. Uses trust-on-first-use (TOFU) -- first registration is accepted; admin can revoke. Station certificate (signed JWT) returned for future auth.
- **Ongoing:** All heartbeats and API requests carry `X-Station-Signature` header (Ed25519 signature of request body). API verifies signature against registered public key.
- **Key rotation:** `POST /api/v1/stations/{id}/rotate-key` -- must be signed with current key.
- **Operator binding:** Operator JWT + station signature together prove "this person on this machine". API rejects mismatched combinations if station is locked to specific operators.

### 6. State machine enforcement

All status enums enforced in a single service layer with explicit transition rules:

```python
# api/services/state_machines.py

COLLECTION_TRANSITIONS = {
    "draft":       ["assigned", "cancelled"],
    "assigned":    ["in_progress", "cancelled"],
    "in_progress": ["paused", "completed", "cancelled"],
    "paused":      ["in_progress", "cancelled"],
    "completed":   [],
    "cancelled":   [],
}

EPISODE_TRANSITIONS = {
    "recording":   ["finalizing", "discarded"],
    "finalizing":  ["completed", "discarded"],
    "completed":   ["flagged"],
    "discarded":   [],
    "flagged":     ["completed", "discarded"],
}

UPLOAD_TRANSITIONS = {
    "pending":      ["uploading", "failed"],
    "uploading":    ["completed", "failed"],
    "completed":    ["verified"],
    "failed":       ["pending"],  # retry
    "verified":     [],
}

QC_TRANSITIONS = {
    "pending":       ["auto_passed", "flagged"],
    "auto_passed":   ["approved"],          # manager confirms
    "flagged":       ["approved", "rejected"],
    "rejected":      [],
    "approved":      [],
}
```

**Separate lifecycles:** Episode status, upload status, and QC status are **independent state machines**. An episode can be `completed` while its upload is `pending` and QC is `null`. This avoids coupling and makes partial failures recoverable.

All transition functions log `status_changed_at` timestamps and emit events.

### 7. Upload observability

Already included in `dataset_uploads` table (see Database Schema):
- `attempt_count` -- how many upload attempts
- `last_attempt_at` -- when last attempt started
- `last_progress_at` -- detect stalls (no progress for >5min = stalled)
- `idempotency_key` -- derived from `episode_id + s3_prefix`, prevents duplicate uploads
- `manifest` JSONB -- per-file SHA-256 hashes for integrity verification

### 8. Dataset identity (self-describing)

Add a `datasets` table to track dataset lineage:
```sql
datasets (id UUID PK, name, collection_id FK, station_id FK,
          schema_version TEXT,           -- 'lerobot_v2.1'
          recorder_version TEXT,         -- git SHA of teleop_recorder
          path_on_station TEXT,
          s3_prefix TEXT,                -- MinIO location
          total_episodes INT DEFAULT 0,
          total_frames BIGINT DEFAULT 0,
          created_at TIMESTAMPTZ)
```

Episodes reference `dataset_id FK` instead of raw path strings. This supports re-encoding videos or rebuilding parquet without losing lineage.

**Self-describing datasets:** The recorder embeds `dataset_id`, `station_id`, and `schema_version` into the Parquet metadata header and `info.json`. Any dataset file can be traced back to its source without external lookup.

### 9. Control leases on IPC server

See Versioned IPC Protocol section for full specification. Summary:
- Only one client holds the write lease at a time
- Non-holders receive broadcasts but cannot send mutating commands
- Lease auto-revokes on disconnect or idle timeout (60s)
- Prevents conflicting commands from multiple clients (e.g., Tauri app + debug script)
- UI shows lease status; non-holder UI shows "read-only" mode

### 10. CI-enforced IPC schema

See Versioned IPC Protocol section for full specification. Summary:
- `backend/dora/schemas/ipc_protocol.py` is single source of truth (Pydantic models)
- `backend/dora/schemas/ipc_protocol.schema.json` is committed golden JSON Schema
- `backend/dora/tests/fixtures/ipc_messages/*.json` are golden payloads (one per message type)
- CI test regenerates schema from Pydantic and diffs against golden file
- CI test verifies round-trip serialization of all golden fixtures
- CI test ensures every message type has a golden fixture
- Prevents accidental protocol drift between Python server and Rust client

---

## DAgger Safety Hardening

**Default behavior on intervention trigger: PAUSE (hold position), not continue.**

The Phase 6 intervention flow is revised:

```
2. AUTOMATED TRIGGER FIRES:
   IF novelty > novelty_threshold OR risk > risk_threshold:
     State -> INTERVENTION_REQUESTED
     Alert to operator: visual flash + audio cue
     DEFAULT: robot pauses in current position (hold joint positions)
     CONFIGURABLE per-task: {"on_trigger": "pause" | "continue" | "slow_down"}
       - "pause": hold position, wait for operator (SAFEST, DEFAULT)
       - "continue": policy keeps running, operator has ~2s window
       - "slow_down": reduce action magnitude to 25% while awaiting operator
     Max response timeout: if operator doesn't respond within configured window,
       robot automatically enters safe hold regardless of mode
```

**Additional DAgger safety guards:**
- `max_response_latency_ms` per-task setting (default 2000ms) -- auto-pause after this
- `novelty_threshold_min` / `novelty_threshold_max` -- caps on auto-calibrated thresholds to prevent gaming or heavy-tail issues
- Calibration on rolling window with separate stats per task phase if phase segmentation is available
- Non-stationarity detection: if intervention rate drifts >2x from budget over 100-step window, alert manager

---

## Versioned IPC Protocol Specification

The existing protocol in `control_node.py` uses ad-hoc JSON messages without versioning, request IDs, or structured errors. This must be hardened before Phases 3-6 add many new message types.

### Protocol file: `backend/dora/schemas/ipc_protocol.py`

Single source of truth for all message types, shared by `control_node.py`, Tauri client, and tests.

### Wire format (unchanged)

- **Client -> Server:** newline-delimited JSON (`\n` terminated)
- **Server -> Client:** 4-byte big-endian length prefix + JSON body

### Message envelope (new)

Every message includes:

```json
{
  "v": 1,                          // protocol version
  "id": "req-abc123",             // request ID (client-generated UUID, echoed in response)
  "type": "...",                   // message type
  "ts": 1706745600000,            // timestamp (ms since epoch)
  ...                              // type-specific fields
}
```

Every response echoes `id` from the request:

```json
{
  "v": 1,
  "id": "req-abc123",             // echoed from request
  "type": "ack",
  "ts": 1706745600001,
  "success": true
}
```

Error envelope:

```json
{
  "v": 1,
  "id": "req-abc123",
  "type": "error",
  "ts": 1706745600001,
  "code": "INVALID_STATE",
  "message": "Cannot start recording while already recording"
}
```

### Complete message catalog

#### Client -> Server (requests)

```python
# --- Control lease (must acquire before sending mutating commands) ---
{"v":1, "id":"...", "type":"acquire_lease",       "ts":..., "client_name": "tauri-app"}
{"v":1, "id":"...", "type":"release_lease",       "ts":...}

# --- Teleop control (requires lease) ---
{"v":1, "id":"...", "type":"enable_teleop",       "ts":..., "enable": true}
{"v":1, "id":"...", "type":"emergency_stop",       "ts":...}

# --- Recording ---
{"v":1, "id":"...", "type":"start_recording",      "ts":...,
 "dataset_path": "/data/datasets/pick_cup_001",
 "task_description": "Pick up red cup",
 "episode_index": 42,
 "cameras": ["wrist_left", "wrist_right", "env1"]}
{"v":1, "id":"...", "type":"stop_recording",       "ts":...}
{"v":1, "id":"...", "type":"discard_recording",    "ts":...}

# --- Task context (Phase 3) ---
{"v":1, "id":"...", "type":"set_task_context",     "ts":...,
 "task_id": "uuid",
 "dataset_name": "pick_cup_001",
 "task_description": "Pick up red cup and place on tray",
 "target_episodes": 50,
 "cameras": ["wrist_left", "wrist_right", "env1"]}

# --- Status ---
{"v":1, "id":"...", "type":"get_status",           "ts":...}

# --- Robot forwarding ---
{"v":1, "id":"...", "type":"enable_robot_forwarding", "ts":..., "enable": true}

# --- VLA / Model (Phase 5) ---
{"v":1, "id":"...", "type":"load_model",           "ts":...,
 "model_type": "openpi",
 "model_path": "/models/openpi-v1/checkpoint",
 "config": {},
 "task_instruction": "Pick up the red cup"}
{"v":1, "id":"...", "type":"unload_model",         "ts":...}
{"v":1, "id":"...", "type":"start_inference",      "ts":...}
{"v":1, "id":"...", "type":"stop_inference",       "ts":...}
{"v":1, "id":"...", "type":"set_control_mode",     "ts":...,
 "mode": "teleop|policy|dagger"}

# --- Evaluation (Phase 5) ---
{"v":1, "id":"...", "type":"start_trial",          "ts":..., "trial_index": 3}
{"v":1, "id":"...", "type":"end_trial",            "ts":...,
 "success": true, "notes": "Clean grasp"}

# --- DAgger (Phase 6) ---
{"v":1, "id":"...", "type":"configure_dagger",     "ts":...,
 "intervention_budget": 0.05,
 "uncertainty_source": "diffusion_loss",
 "on_trigger": "pause",
 "max_response_latency_ms": 2000}
{"v":1, "id":"...", "type":"dagger_intervene",     "ts":...,
 "trigger": "manual"}
{"v":1, "id":"...", "type":"dagger_release",       "ts":...}
```

#### Server -> Client (responses and broadcasts)

```python
# --- Lease responses ---
{"v":1, "id":"req-abc123", "type":"lease_granted", "ts":...,
 "lease_id": "uuid", "ttl_secs": 60}
{"v":1, "id":"req-abc123", "type":"lease_denied", "ts":...,
 "current_holder": "tauri-app", "held_since": 1706745600000}

# --- Lease broadcasts (to all clients) ---
{"v":1, "id":null, "type":"lease_changed", "ts":...,
 "holder": "tauri-app", "lease_id": "uuid"}
{"v":1, "id":null, "type":"lease_released", "ts":...}

# --- Acknowledgment (response to any request) ---
{"v":1, "id":"req-abc123", "type":"ack", "ts":...,
 "success": true}

# --- Error (response to any request) ---
{"v":1, "id":"req-abc123", "type":"error", "ts":...,
 "code": "INVALID_STATE",
 "message": "Cannot start recording while already recording"}

# --- Periodic status broadcast (5Hz) ---
{"v":1, "id":null, "type":"status", "ts":...,
 "recording": {
   "state": "recording", "is_recording": true,
   "episode_index": 42, "dataset_path": "...",
   "frame_count": 690, "duration_secs": 23.0,
   "memory_mb": 128.5, "state_count": 1380,
   "action_count": 1380, "encoding_progress": null
 },
 "teleop": {
   "enabled": true, "leader_connected": true,
   "follower_connected": true, "tracking_error": 0.012
 }}

# --- Camera frames broadcast (~30Hz) ---
{"v":1, "id":null, "type":"camera_frames", "ts":...,
 "frames": [
   {"camera": "wrist_left", "image": "data:image/jpeg;base64,...",
    "width": 640, "height": 480}
 ]}

# --- Robot frame (60Hz when forwarding enabled) ---
{"v":1, "id":null, "type":"robot_frame", "ts":...,
 "state": {"timestamp_ns": ..., "position": [...], "velocity": [...], "effort": [...]},
 "action": {"timestamp_ns": ..., "position": [...]}}

# --- VLA status broadcast (Phase 5, when model loaded) ---
{"v":1, "id":null, "type":"vla_status", "ts":...,
 "model_loaded": true, "model_type": "openpi",
 "inference_active": true, "inference_hz": 5.2,
 "gpu_utilization_pct": 78.5}

# --- DAgger status broadcast (Phase 6, when in DAgger mode) ---
{"v":1, "id":null, "type":"dagger_status", "ts":...,
 "mode": "policy_active",
 "intervention_count": 3, "total_steps": 500,
 "intervention_ratio": 0.12,
 "current_novelty": 0.23, "current_risk": 0.15,
 "novelty_threshold": 0.65, "risk_threshold": 0.70}

# --- Intervention alert (Phase 6, robot-gated trigger) ---
{"v":1, "id":null, "type":"intervention_requested", "ts":...,
 "reason": "high_novelty",
 "novelty_score": 0.85, "risk_score": 0.3,
 "action_taken": "pause"}

# --- Evaluation status broadcast (Phase 5, during eval) ---
{"v":1, "id":null, "type":"eval_status", "ts":...,
 "trial_index": 5, "total_trials": 20,
 "successes": 3, "failures": 2,
 "current_trial_active": true,
 "current_trial_duration_secs": 12.5}
```

### Control Leases

The IPC server enforces **single-writer semantics** via control leases. Only one client at a time may hold the write lease and send commands that mutate state (recording, teleop, model loading, DAgger). All other connected clients are **read-only** -- they receive broadcasts (status, camera frames, robot state) but their command requests are rejected with `LEASE_NOT_HELD`.

**Lease lifecycle:**

```
Client connects -> sends acquire_lease -> server grants if no current holder
                                       -> server rejects with LEASE_HELD if taken
Lease holder disconnects -> lease auto-released
Lease holder sends release_lease -> lease released
Lease holder idle for >60s -> lease auto-revoked (configurable timeout)
```

**Lease IPC messages:**

```python
# Client -> Server
{"v":1, "id":"...", "type":"acquire_lease",   "ts":..., "client_name": "tauri-app"}
{"v":1, "id":"...", "type":"release_lease",   "ts":...}

# Server -> Client (response)
{"v":1, "id":"...", "type":"lease_granted",   "ts":..., "lease_id": "uuid", "ttl_secs": 60}
{"v":1, "id":"...", "type":"lease_denied",    "ts":..., "current_holder": "tauri-app", "held_since": 1706745600000}

# Server -> All Clients (broadcast when lease changes)
{"v":1, "id":null,  "type":"lease_changed",   "ts":..., "holder": "tauri-app", "lease_id": "uuid"}
{"v":1, "id":null,  "type":"lease_released",  "ts":...}

# Error response when non-holder sends a command
{"v":1, "id":"req-abc", "type":"error", "ts":..., "code": "LEASE_NOT_HELD", "message": "..."}
```

**Read-only operations** (always allowed regardless of lease): `get_status`, `enable_robot_forwarding` (read-only forwarding of robot state for monitoring).

**Why leases:** Without leases, two Tauri instances (or a Tauri app + a debug script) could simultaneously send conflicting commands (one starts recording while another enables teleop with different params). The lease makes the "who is in control" question explicit and visible in the UI.

### Error codes

```python
ERROR_CODES = {
    "INVALID_STATE":    "Operation not valid in current state",
    "NOT_CONNECTED":    "No Dora connection",
    "MODEL_NOT_LOADED": "No VLA model loaded",
    "GPU_UNAVAILABLE":  "No GPU available for inference",
    "INVALID_PARAMS":   "Missing or invalid parameters",
    "UNKNOWN_TYPE":     "Unknown message type",
    "LEASE_NOT_HELD":   "Command requires control lease",
    "LEASE_HELD":       "Lease already held by another client",
    "INTERNAL_ERROR":   "Internal error",
}
```

### Protocol implementation pattern

```python
# dora/schemas/ipc_protocol.py -- single canonical schema
from pydantic import BaseModel
from typing import Literal, Optional, Union
from enum import Enum

class ControlMode(str, Enum):
    TELEOP = "teleop"
    POLICY = "policy"
    DAGGER = "dagger"

class DaggerOnTrigger(str, Enum):
    PAUSE = "pause"
    CONTINUE = "continue"
    SLOW_DOWN = "slow_down"

class MessageBase(BaseModel):
    v: int = 1
    id: Optional[str] = None
    ts: int  # ms since epoch
    type: str

class EnableTeleopRequest(MessageBase):
    type: Literal["enable_teleop"] = "enable_teleop"
    enable: bool

class StartRecordingRequest(MessageBase):
    type: Literal["start_recording"] = "start_recording"
    dataset_path: str
    task_description: str = ""
    episode_index: int = 0
    cameras: list[str] = []

# ... etc for all message types

class AckResponse(MessageBase):
    type: Literal["ack"] = "ack"
    success: bool

class ErrorResponse(MessageBase):
    type: Literal["error"] = "error"
    code: str
    message: str
```

This Pydantic schema file:
- Is the **single source of truth** for the protocol
- Can be imported by `control_node.py` for validation
- Can generate JSON Schema for the Tauri Rust client (via `schema_json()`)
- Makes protocol drift between Python and Rust sides visible at the schema level

### CI-Enforced Schema (Golden Fixtures)

The IPC protocol schema must be enforced in CI to prevent accidental drift between Python and Rust sides.

**Golden files committed to repo:**

```
dora/schemas/ipc_protocol.schema.json       # JSON Schema generated from Pydantic
dora/tests/fixtures/ipc_messages/
  enable_teleop.json                        # valid example payload
  start_recording.json
  acquire_lease.json
  status_broadcast.json
  camera_frames_broadcast.json
  dagger_status_broadcast.json
  error_response.json
  ... (one per message type)
```

**CI test (`backend/dora/tests/test_ipc_schema.py`):**

```python
def test_schema_matches_golden():
    """Regenerate JSON schema from Pydantic models, diff against committed golden file."""
    from dora.schemas.ipc_protocol import generate_json_schema
    generated = generate_json_schema()
    golden = Path("dora/schemas/ipc_protocol.schema.json").read_text()
    assert generated == golden, (
        "IPC schema has drifted! Run `python -m dora.schemas.ipc_protocol --update` "
        "to regenerate, then review and commit the changes."
    )

def test_golden_fixtures_roundtrip():
    """Every golden fixture must parse and re-serialize without loss."""
    for fixture_path in Path("dora/tests/fixtures/ipc_messages").glob("*.json"):
        raw = json.loads(fixture_path.read_text())
        msg = parse_ipc_message(raw)  # Pydantic discriminated union
        reserialized = json.loads(msg.model_dump_json())
        assert reserialized == raw, f"Round-trip failed for {fixture_path.name}"

def test_all_message_types_have_fixtures():
    """Every registered message type must have at least one golden fixture."""
    fixture_types = {json.loads(p.read_text())["type"]
                     for p in Path("dora/tests/fixtures/ipc_messages").glob("*.json")}
    schema_types = get_all_message_types()  # reads from Pydantic union
    missing = schema_types - fixture_types
    assert not missing, f"Missing golden fixtures for: {missing}"
```

**Update workflow:** When adding a new message type:
1. Add Pydantic model to `ipc_protocol.py`
2. Run `python -m dora.schemas.ipc_protocol --update` to regenerate JSON schema
3. Add a golden fixture JSON file for the new type
4. CI passes

This ensures the Tauri Rust client (which may use the JSON Schema to generate types via `typify` or similar) is always in sync with the Python server.

---

## Cross-Cutting Concerns (from Phase 0 onward)

### Observability

From day 1, all components emit structured logs:

```python
# Structured logging format (JSON lines)
{"ts": "2026-02-01T10:30:00Z", "level": "info", "component": "control_node",
 "station_id": "station-01", "msg": "Recording started", "episode_index": 42}
```

Key metrics to track:
- Heartbeat latency (station -> API round-trip)
- Upload throughput (MB/s per station, queue depth)
- Recording failure rate (discard / total)
- Disk pressure per station
- Inference latency (VLA model)

Trace IDs: every request through the chain (Tauri -> IPC -> control_node -> recorder) carries a `trace_id` for correlation.

### Time sync

Robotics data pipelines are time-sensitive:
- All stations must run NTP (or PTP for sub-ms accuracy)
- Episodes record both `wall_clock_ns` (UTC) and `monotonic_ns` (relative to session start)
- Dummy data (Phase 0) must also generate realistic timestamps with configurable clock drift for testing alignment bugs

### Fleet versioning

Each station reports on heartbeat:
```json
{"station_app_version": "0.3.2", "git_sha": "abc123",
 "dora_version": "0.4.1", "recorder_version": "0.1.0"}
```

Dashboard shows version matrix across fleet. Manager can see which stations need updates.

### Camera frame backpressure (Phase 2)

The Tauri app must NOT naively forward all 30fps base64 frames to React:
- Keep a **latest-only** ring buffer per camera in the Rust backend
- Emit to frontend at display rate (15-30fps), dropping intermediate frames
- Full-rate recording stays inside Dora only (never touches the UI path)
- If the webview falls behind, frames are dropped, not queued

### Tauri safe mode

If the IPC socket disconnects or crashes:
- E-stop button remains functional (sends SIGTERM to Dora process directly)
- "Safe mode" banner appears with Dora process restart button
- Operator can still view task queue and mark episodes offline

### Hardware E-stop bridge (optional, recommended for production)

For safety-critical deployments, add a hardware button router (Teensy/ESP32) connected via USB-Serial:
- Bypasses the OS keyboard buffer and React event loop entirely
- Tauri reads serial port directly in Rust backend
- Physical red button maps to immediate SIGTERM to Dora process + arm safe position
- Independent from IPC socket health

### Unix socket zombie management

The `control_node.py` already calls `os.unlink()` on startup (line 130-131). The Tauri `ipc_client.rs` must also implement:
- Robust **reconnect loop** with exponential backoff (1s, 2s, 4s, 8s, max 30s)
- Connection health monitoring (detect half-open sockets)
- Graceful degradation to safe mode on sustained disconnect

### Remote dataflow orchestration (Phase 7)

The Tauri app exposes a local API endpoint that the Manager Dashboard can call:
- `POST /station-api/dataflow/stop` -- stop current Dora dataflow
- `POST /station-api/dataflow/start` -- start with new config (template + overrides)
- `GET /station-api/dataflow/status` -- current dataflow state

This allows managers to remotely update model checkpoints across the fleet without walking to each station. The station-local API is authenticated via the same station keypair.

### Schema additions

- `episodes.lerobot_version TEXT` -- recording schema version for parsing older Parquet files
- `stations.dora_version TEXT` -- detect version mismatches across fleet
- `stations.recorder_version TEXT` -- git SHA of teleop_recorder build

### Video transcoding note

The existing Rust recorder (`teleop_recorder/src/encoder.rs` + `video_writer.rs`) does **H.264 encoding on-the-fly** using FFmpeg bindings. Camera frames arrive as JPEG, get decoded and encoded to H.264 in real-time. Output files are already MP4 -- no post-processing transcoding step. What gets uploaded to MinIO is already encoded. The CPU cost is on the station during recording.

---

## Critical Files Reference

| File | Role | Modified In |
|------|------|-------------|
| `backend/dora/schemas/ipc_protocol.py` | IPC message schema -- single source of truth (NEW) | Phase 0 (first file) |
| `backend/dora/schemas/ipc_protocol.schema.json` | Golden JSON Schema (generated, committed) | Phase 0 |
| `backend/dora/tests/fixtures/ipc_messages/*.json` | Golden IPC payloads per message type | Phase 0, 3, 5, 6 |
| `backend/dora/tests/test_ipc_schema.py` | CI schema drift + round-trip test | Phase 0 |
| `backend/dora/operators/python/control_node.py` | IPC bridge, command routing, control leases | Phase 0, 3, 5, 6 |
| `backend/dora/operators/python/recorder_node.py` | Recording pipeline | Phase 3, 6 |
| `backend/dora/operators/python/teleop_controller.py` | Teleop logic | Phase 6 |
| `backend/dora/operators/rust/teleop_recorder/src/parquet_writer.rs` | Parquet schema | Phase 6 |
| `backend/dora/schemas/types.py` | Arrow data schemas | Phase 5, 6 |
| `backend/dora/dataflows/test_full_stack.yaml` | Smoke test dataflow (dummy nodes) | Phase 0 |
| `frontend/station/src-tauri/src/station_identity.rs` | Ed25519 keypair + hardware fingerprint (NEW) | Phase 2 |
| `frontend/station/src-tauri/src/ipc_client.rs` | Unix socket client + lease management (NEW) | Phase 2 |
| `frontend/station/src-tauri/src/s3_pusher.rs` | S3 multipart upload + per-file manifest (NEW) | Phase 3 |
