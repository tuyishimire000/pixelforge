# Architecture

**Analysis Date:** 2026-02-06

## Pattern Overview

**Overall:** Distributed multi-tier system with centralized API gateway, robot dataflow orchestration, and station network.

**Key Characteristics:**
- **API-First Backend:** FastAPI-based REST API with WebSocket support for real-time updates
- **Dataflow-Driven Robot Control:** DORA-based distributed task graph execution for teleoperation dataflows
- **Station Registry & Auth:** Edge stations (teleop controllers) authenticate via Ed25519 signatures and public key infrastructure
- **Desktop Application Layer:** Tauri-based client for station management and monitoring
- **Async-First Patterns:** All database operations use SQLAlchemy async, WebSocket connections async-driven

## Layers

**API Layer (`api/`):**
- Purpose: RESTful service providing authentication, resource management, and real-time coordination
- Location: `api/main.py` (FastAPI app factory), `api/routers/`
- Contains: Route handlers, request/response schemas, middleware (auth, station signature verification)
- Depends on: SQLAlchemy ORM for database access, JWT/cryptography for authentication
- Used by: Station network, desktop clients (via HTTP/WebSocket)

**Database Layer (`api/`):**
- Purpose: Persistent storage for users, stations, tasks, trials, episodes, collections, uploads
- Location: `api/models/`, `api/database.py`, `api/migrations/`
- Contains: SQLAlchemy ORM models, Alembic migration scripts
- Depends on: PostgreSQL (production) or SQLite (testing)
- Used by: All API routers and services

**Service Layer (`api/services/`):**
- Purpose: Business logic for authentication, station management, state machines, cryptography
- Location: `api/services/auth_service.py`, `api/services/station_service.py`, `api/services/state_machines.py`, `api/services/crypto.py`
- Contains: Pure functions for token creation/verification, password hashing, station registration workflow
- Depends on: Config settings, database models
- Used by: Routers and middleware

**Middleware Layer (`api/middleware/`):**
- Purpose: Cross-cutting concerns for authentication and request verification
- Location: `api/middleware/auth.py`, `api/middleware/station_auth.py`
- Contains: HTTP Bearer token validation, station signature verification, role-based access control
- Depends on: Auth services, database for user/station lookups
- Used by: All protected endpoints as FastAPI dependencies

**Dataflow Orchestration (`dora/`):**
- Purpose: Real-time robotics control via DORA task graphs and distributed operators
- Location: `dora/dataflows/` (YAML configs), `dora/operators/` (Python/Rust implementations)
- Contains: Operator implementations (leader_node, follower_node, teleop_controller, recorder), dataflow definitions
- Depends on: DORA runtime, ROS-like message passing, hardware interfaces (CAN bus)
- Used by: Robot hardware, recording pipeline, teleoperation workflows

**IPC Protocol (`teleop_ipc/`):**
- Purpose: Pydantic-based schema for Unix socket communication between processes
- Location: `teleop_ipc/ipc_protocol.py`, `teleop_ipc/ipc_protocol.schema.json`
- Contains: Message type definitions (requests, responses, errors), type validation
- Depends on: Pydantic v2
- Used by: Dataflow operators, station recording service

**Station Application (`station/`):**
- Purpose: Desktop Tauri application for station management and monitoring
- Location: `station/src/` (React frontend), `station/src-tauri/src/` (Rust backend)
- Contains: React components, Tauri commands (Rust), websocket integration
- Depends on: Tauri runtime, FastAPI backend
- Used by: Station operators and managers

## Data Flow

**Authentication Flow:**

1. User sends login credentials to `POST /api/v1/auth/login`
2. `auth.py` router verifies password via `auth_service.verify_password()`
3. Service creates JWT access token and refresh token
4. User receives tokens, stores refresh token securely
5. Subsequent requests include JWT in Authorization header
6. `middleware/auth.py` `get_current_user()` validates token and loads User from database
7. Role check via `require_role()` enforces authorization

**Station Registration (TOFU):**

1. Station generates Ed25519 keypair locally
2. Station sends `POST /api/v1/stations/register` with public key + hardware fingerprint
3. `station_service.register_station()` creates station record with public key
4. Station stores key mapping for future signed requests
5. On subsequent requests (heartbeat, events), station signs payload with private key
6. `middleware/station_auth.py` `verify_station_signature()` validates signature using stored public key

**Teleoperation Dataflow:**

1. DORA runtime loads `dora/dataflows/teleop.yaml`
2. Three operators initialize in parallel:
   - `leader_node`: Reads leader arm joint/gripper/button state at 60Hz via CAN
   - `follower_node`: Receives teleop commands and executes on follower arm via CAN
   - `teleop_controller`: Processes leader inputs, applies control laws, sends commands
3. Leader node publishes joint_state, gripper_state, button_state as PyArrow arrays
4. Controller receives updates via dataflow subscriptions
5. Controller outputs command to follower (velocity/position targets)
6. Follower executes and publishes feedback joint_state
7. All outputs timestamped in nanoseconds for synchronization

**Recording Pipeline:**

1. API receives `POST /api/v1/trials` to create trial record
2. Dataflow operator sends IPC message `start_recording` via Unix socket
3. Recorder subscribes to dataflow outputs (leader joints, gripper, camera feeds)
4. Data written to dataset directory with timestamps
5. On completion, `stop_recording` IPC message triggers finalization
6. API receives webhook or polls for completion, updates trial status

**LeRobot v2.1 Dataset Format (Rust recorder output):**

The Rust recorder (`dora/operators/rust/teleop_recorder/`) writes datasets that are directly loadable by the LeRobot Python library. Key format details:

- **Arrow crate**: Uses `arrow` + `parquet` (Apache Arrow-rs v53), NOT arrow2/parquet2.
- **Parquet schema**: `observation.state` and `action` are `list<float32>` columns (not per-joint scalars). Video references are `struct{path: utf8, timestamp: float32}` columns named `observation.images.{camera}`.
- **Data types**: All numeric data is `Float32` (not Float64). Index columns are `Int64`.
- **Timestamps**: Relative to episode start (`frame_index / fps`), NOT absolute Unix epoch.
- **Global index**: `index` column accumulates across all episodes in the dataset (episode 0 frames 0..299, episode 1 frames 300..699, etc.).
- **task_index**: Column referencing the task in `meta/tasks.jsonl`.
- **Video paths**: Dot-separated `videos/chunk-000/observation.images.{camera}/episode_NNNNNN.mp4` (NOT nested `observation/images/{camera}/`).
- **Path templates** in info.json: `{episode_chunk:03d}`, `{episode_index:06d}`, `{video_key}`.
- **Statistics**: `meta/episodes_stats.jsonl` has per-episode mean/std/min/max for `observation.state` and `action`.
- **info.json fields**: Includes `total_tasks`, `total_videos`, `task_index` in features schema.
- **PyO3 Cargo.toml note**: `extension-module` is a feature flag (not a default pyo3 dep feature) so `cargo test --lib` can link without Python.

**State Management:**

- **User sessions:** Stored in `sessions` table with refresh token rotation
- **Station status:** Tracked via `last_heartbeat` timestamp and status enum in Station model
- **Task lifecycle:** Status transitions (created → assigned → started → completed) tracked via Task model
- **Trial recording:** Status persisted in Trial and Episode models with dataset path references

## Key Abstractions

**Operator:**
- Purpose: Encapsulates a processing node in the dataflow graph (pure computation or hardware interface)
- Examples: `dora/operators/python/leader_node.py`, `dora/operators/python/teleop_controller.py`
- Pattern: Inherits from DORA `Node`, implements event loop with type-driven dispatch (`event["type"]`)

**Dataflow:**
- Purpose: Declarative graph of operator dependencies and message routing
- Examples: `dora/dataflows/teleop.yaml`, `dora/dataflows/teleop_recording_bimanual.yaml`
- Pattern: YAML file defining nodes, inputs, outputs, environment variables; processed by DORA CLI

**Router (FastAPI):**
- Purpose: Groups related endpoints with shared tags and prefix
- Examples: `api/routers/auth.py`, `api/routers/stations.py`, `api/routers/tasks.py`
- Pattern: Each router instantiates `APIRouter(prefix=...)`, decorates handlers with `@router.get/post/patch`, registers in `main.py`

**Schema (Pydantic):**
- Purpose: Request/response validation and serialization via type annotations
- Examples: `api/schemas/auth.py` (LoginRequest, TokenResponse), `teleop_ipc/ipc_protocol.py` (IpcMessage types)
- Pattern: Inherit from `BaseModel`, define fields with type hints, leverage Pydantic for validation

**Model (SQLAlchemy ORM):**
- Purpose: Database table abstraction with type safety and relationships
- Examples: `api/models/user.py` (User, Session), `api/models/station.py` (Station, StationEvent)
- Pattern: Inherit from `Base` (DeclarativeBase), use `Mapped[T]` and `mapped_column()` for fields

**Middleware (FastAPI dependency):**
- Purpose: Reusable request processing logic injected via `Depends()`
- Examples: `api/middleware/auth.py` (get_current_user), `api/middleware/station_auth.py` (verify_station_signature)
- Pattern: Async function that extracts/validates request context, returns user/station or raises HTTPException

**Service:**
- Purpose: Pure business logic layer (stateless, testable functions)
- Examples: `api/services/auth_service.py` (token/password operations), `api/services/station_service.py` (registration workflow)
- Pattern: Module of functions, no class/instance state, imported by routers/middleware

## Entry Points

**API Server:**
- Location: `api/main.py`
- Triggers: `uvicorn api.main:app --host 0.0.0.0 --port 8000`
- Responsibilities: Create FastAPI app, register routers, apply middleware (CORS), start event loop

**Leader Node (Operator):**
- Location: `dora/operators/python/leader_node.py`
- Triggers: DORA scheduler (via dataflow YAML definition)
- Responsibilities: Connect to CAN hardware, read arm joint/gripper/button state, publish as PyArrow data

**Dataflow:**
- Location: `dora/dataflows/teleop.yaml` (and others)
- Triggers: `dora up dora/dataflows/teleop.yaml`
- Responsibilities: Instantiate operators, establish message subscriptions, manage event loop

**Station Desktop App:**
- Location: `station/src-tauri/src/lib.rs` and `station/src/main.tsx`
- Triggers: Desktop application launch (Tauri runner)
- Responsibilities: Render UI, invoke Rust commands, manage WebSocket connection to API

## Error Handling

**Strategy:** Multilayered with HTTPException for API, explicit error messages, signal-based graceful shutdown

**Patterns:**

**API Layer (routers):**
- Raise `HTTPException(status_code=..., detail="message")` for client-facing errors
- Return 401 for auth failures, 403 for forbidden, 404 for not found, 400 for bad request
- Example in `api/routers/auth.py`: `raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")`

**Dataflow Layer (operators):**
- Try/except around hardware I/O with logging via print statements
- Signal handlers (SIGINT, SIGTERM) trigger graceful shutdown
- Example in `dora/operators/python/leader_node.py`: Smooth return-to-home on shutdown, timeout protection

**Station Auth:**
- Invalid signatures raise HTTPException 401
- Missing public key raises HTTPException 403
- Example in `api/middleware/station_auth.py`

**Database:**
- SQLAlchemy async sessions handle connection pooling
- Alembic migrations manage schema evolution with version control

## Episode Deletion & Trash System

**Overview:** Episodes use soft-delete with recoverable local trash and API-side `discarded` status. Deletion is a coordinated multi-layer operation spanning the Tauri station, local filesystem, dataset metadata, and remote API.

**Deletion Flow (9 steps in `station/src-tauri/src/commands.rs::delete_episode`):**

1. **Block active uploads** — Reject deletion if the episode has an `in_progress` upload.
2. **Cancel pending uploads** — Remove `pending`/`failed` upload records from SQLite.
3. **Look up episode** — Find `EpisodeRecord` from in-memory cache or SQLite fallback (needs collection_id, dataset_path, episode_index, etc.).
4. **Move files to per-dataset trash** — Walk the dataset directory, find all files matching `episode_{index:06d}.*` (parquet, video, etc.), move them to `{dataset}/.trash/{stem}_{timestamp}/` preserving directory structure.
5. **Write trash manifest** — Save `trash_manifest.json` inside the trash directory with episode metadata and file list for future restoration.
6. **Update `meta/episodes.jsonl`** — Remove the deleted episode's line (atomic write via temp+rename).
7. **Update `meta/info.json`** — Recompute `total_episodes`, `total_frames`, and `splits.train` from remaining episodes (atomic write via temp+rename).
8. **PATCH API** — Set episode status to `discarded` (best-effort, non-fatal on failure).
9. **Delete local records** — Remove from SQLite `episodes` table and in-memory `Vec<EpisodeRecord>`.

**Key implementation files:**
- `station/src-tauri/src/trash.rs` — `TrashManifest` struct, `write_trash_manifest()`, `update_dataset_metadata_after_deletion()`.
- `station/src-tauri/src/commands.rs` — `delete_episode()` Tauri command (orchestrates all 9 steps), `restore_episode()` (scaffold, not yet implemented).
- `station/src/stores/taskStore.ts` — `deleteEpisode()` action (calls Tauri command, reloads episode list).
- `api/models/episode.py` — Partial unique index `uq_episodes_collection_index_station` with `WHERE status != 'discarded'`. This allows gap-filling: a new recording can reuse the same `(collection, index, station)` slot after the previous episode was discarded.
- `api/migrations/versions/cacfef7b4658_partial_unique_index_episodes.py` — Migration that creates the partial unique index.

**Dataset path resolution gotcha:**
`EpisodeRecord.dataset_path` may be relative (e.g., `task_name/dataset`) or absolute. The deletion code resolves it against `app_state.recording_path` when relative: `{recording_path}/{dataset_path}`.

**Gap-filling index allocation:**
The dora recorder (`dora/operators/rust/teleop_recorder/src/dataset.rs`) assigns episode indices by scanning existing `episode_*.parquet` files in `data/chunk-000/` and using `max_index + 1`. After deletion, this naturally fills gaps since the deleted parquet is gone. The `info.json` update uses `count_episode_parquets()` (actual file count) for `total_episodes`, not sequential numbering.

**Restore (not yet implemented):**
`restore_episode()` is scaffolded — will read `trash_manifest.json`, move files back, re-insert SQLite record, and PATCH the API.

## Cross-Cutting Concerns

**Logging:**
- API: FastAPI default logging via uvicorn/Starlette
- Dataflow: Print-based stdout logging with timestamps and node ID prefix (e.g., `[leader_node]`)
- No centralized log aggregation yet

**Validation:**
- API: Pydantic schemas validate all request bodies and path parameters
- Dataflow: DORA validates message schema compatibility via Arrow/Protobuf
- IPC: Pydantic v2 validates all Unix socket messages against `ipc_protocol.py`

**Authentication:**
- API: JWT tokens (HS256) with expiry, role claim for authorization
- Station: Ed25519 signature verification on payload + timestamp
- WebSocket: Token passed as query parameter, validated on connection

**Cryptography:**
- JWT: `python-jose[cryptography]` for signing/verification
- Passwords: bcrypt with salting via `passlib[bcrypt]`
- Station signatures: Ed25519 via `PyNaCl` (implied by imports in code)

---

*Architecture analysis: 2026-02-06*
