# Codebase Structure

**Analysis Date:** 2026-02-06

## Directory Layout

```
teleop-manager/
├── api/                           # Central FastAPI REST service
│   ├── main.py                    # App factory and router registration
│   ├── config.py                  # Pydantic settings (env-based config)
│   ├── database.py                # SQLAlchemy async engine and session factory
│   ├── pyproject.toml             # Python dependencies and project metadata
│   ├── requirements.txt           # Legacy pip requirements
│   ├── models/                    # SQLAlchemy ORM models (tables)
│   │   ├── __init__.py            # Exports Base and all models
│   │   ├── user.py                # User, Session (auth models)
│   │   ├── station.py             # Station, StationEvent
│   │   ├── task.py                # Task, Model
│   │   ├── collection.py          # TaskCollection
│   │   ├── episode.py             # Episode
│   │   ├── trial.py               # Trial
│   │   └── upload.py              # DatasetUpload, QcResult
│   ├── routers/                   # API endpoints (grouped by resource)
│   │   ├── auth.py                # Login, refresh, me endpoints
│   │   ├── stations.py            # Station CRUD, register, heartbeat, events, key rotation
│   │   ├── tasks.py               # Task CRUD endpoints
│   │   ├── episodes.py            # Episode endpoints
│   │   ├── collections.py         # Collection endpoints
│   │   ├── trials.py              # Trial endpoints
│   │   ├── models.py              # Model endpoints
│   │   ├── dashboard.py           # Dashboard aggregation endpoints
│   │   └── ws.py                  # WebSocket for real-time station updates
│   ├── schemas/                   # Pydantic validation models (request/response)
│   │   ├── auth.py                # LoginRequest, TokenResponse, UserResponse
│   │   ├── station.py             # StationCreate, StationRegister, StationResponse, etc.
│   │   ├── task.py                # TaskCreate, TaskUpdate, TaskResponse
│   │   ├── episode.py             # Episode schemas
│   │   ├── collection.py          # Collection schemas
│   │   ├── trial.py               # Trial schemas
│   │   ├── model.py               # Model schemas
│   │   ├── common.py              # Shared schema patterns (pagination, etc.)
│   │   └── user.py                # UserResponse
│   ├── services/                  # Business logic (stateless functions)
│   │   ├── auth_service.py        # hash_password, verify_password, create tokens, decode tokens
│   │   ├── station_service.py     # register_station, rotate_station_key, log_station_event, process_heartbeat
│   │   ├── crypto.py              # Cryptographic utilities
│   │   └── state_machines.py      # State transition logic (task/trial/episode lifecycle)
│   ├── middleware/                # Request processing (FastAPI dependencies)
│   │   ├── auth.py                # get_current_user, require_role
│   │   └── station_auth.py        # verify_station_signature
│   ├── migrations/                # Alembic database migrations
│   │   ├── alembic.ini            # Alembic config
│   │   └── versions/              # Versioned migration scripts
│   ├── scripts/                   # Utility scripts
│   │   └── seed_test_data.py      # Test data seeding
│   └── tests/                     # Pytest integration/unit tests
│
├── dora/                          # DORA dataflow orchestration (robotics)
│   ├── pyproject.toml             # DORA dependencies
│   ├── operators/                 # Dataflow operators (nodes)
│   │   ├── python/                # Python operator implementations
│   │   │   ├── leader_node.py     # Leader arm input (CAN interface, joint/gripper/button state)
│   │   │   ├── follower_node.py   # Follower arm output (command execution via CAN)
│   │   │   ├── teleop_controller.py # Control law and kinematic transformation
│   │   │   ├── robot_interface.py # Hardware abstraction for I2RT YAM arms
│   │   │   ├── dummy_robot.py     # Simulation/testing without hardware
│   │   │   ├── dummy_camera_node.py # Simulated camera for testing
│   │   │   ├── camera_node.py     # Real camera feed publishing
│   │   │   ├── control_node.py    # Alternative control implementation
│   │   │   ├── recorder_node.py   # Dataset recording to disk
│   │   │   └── recorder_dummy.py  # Mock recorder for testing
│   │   └── rust/                  # Rust operator (performance-critical)
│   │       └── teleop_recorder/   # High-speed recording operator
│   ├── dataflows/                 # DORA dataflow definitions (YAML)
│   │   ├── teleop.yaml            # Single-arm teleoperation (leader-follower)
│   │   ├── teleop_bimanual.yaml   # Two-arm bimanual teleoperation
│   │   ├── teleop_recording.yaml  # With recording pipeline
│   │   ├── teleop_recording_bimanual.yaml # Bimanual with recording
│   │   ├── test_teleop.yaml       # Testing variant
│   │   ├── test_full_stack.yaml   # Full integration test
│   │   └── generated/             # Code generated from dataflow definitions
│   ├── schemas/                   # PyArrow/Protobuf message schemas
│   ├── tests/                     # DORA-specific tests
│   │   └── fixtures/              # Test data and fixtures
│   └── out/                       # Generated artifacts from dataflow builds
│
├── station/                       # Desktop Tauri application
│   ├── src/                       # React frontend
│   │   ├── main.tsx               # React entry point
│   │   ├── App.tsx                # Root React component
│   │   ├── App.css                # Styling
│   │   └── assets/                # Static assets (icons, images)
│   ├── src-tauri/                 # Tauri Rust backend
│   │   ├── src/
│   │   │   ├── lib.rs             # Rust command definitions (Tauri handlers)
│   │   │   └── main.rs            # Rust entry point
│   │   ├── tauri.conf.json        # Tauri app configuration
│   │   ├── Cargo.toml             # Rust dependencies
│   │   ├── capabilities/          # Tauri permission scopes
│   │   ├── icons/                 # Application icons
│   │   └── target/                # Compiled Rust binaries
│   ├── vite.config.ts             # Vite bundler configuration
│   ├── index.html                 # HTML entry point
│   ├── package.json               # NPM dependencies and scripts
│   ├── dist/                      # Built frontend assets
│   ├── public/                    # Static public assets
│   └── node_modules/              # NPM packages
│
├── teleop_ipc/                    # IPC protocol schema (Unix socket messages)
│   ├── __init__.py                # Package init
│   ├── ipc_protocol.py            # Pydantic message definitions (source of truth)
│   └── ipc_protocol.schema.json   # Generated JSON schema export
│
├── .planning/                     # GSD planning artifacts
│   └── codebase/                  # Codebase analysis documents
│       ├── ARCHITECTURE.md        # Architecture and layers (this set)
│       ├── STRUCTURE.md           # File organization and layout (this set)
│       ├── STACK.md               # Tech stack and dependencies
│       ├── INTEGRATIONS.md        # External services and APIs
│       ├── CONVENTIONS.md         # Coding patterns and style
│       ├── TESTING.md             # Test framework and patterns
│       └── CONCERNS.md            # Technical debt and issues
│
└── PLATFORM_DESIGN.md             # Overall platform design document
```

## Directory Purposes

**`api/`:**
- Purpose: Central FastAPI service for resource management, authentication, and real-time coordination
- Contains: REST endpoints, database models, business logic, middleware
- Key files: `main.py` (app factory), `config.py` (settings), `database.py` (connection)
- Access pattern: All requests go through FastAPI routers

**`dora/`:**
- Purpose: Robotics dataflow orchestration engine for real-time teleoperation and recording
- Contains: Operator implementations, dataflow definitions, test fixtures
- Key files: `operators/python/*.py` (operator code), `dataflows/*.yaml` (execution plans)
- Access pattern: DORA CLI loads YAML and spawns operators; operators communicate via message passing

**`station/`:**
- Purpose: Desktop application for station (controller) management and monitoring
- Contains: React UI components, Tauri Rust backend, build configuration
- Key files: `src/App.tsx` (React root), `src-tauri/src/lib.rs` (Rust commands)
- Access pattern: User launches app, UI communicates with Tauri backend, which calls API

**`teleop_ipc/`:**
- Purpose: Message protocol definition for inter-process communication via Unix sockets
- Contains: Pydantic type definitions, JSON schema export
- Key files: `ipc_protocol.py` (schema source of truth)
- Access pattern: Operators and recording service import and validate messages

## Key File Locations

**Entry Points:**

| File | Purpose |
|------|---------|
| `api/main.py` | FastAPI application factory; `app = create_app()` is WSGI entry point |
| `api/config.py` | Configuration via pydantic-settings; uses env vars with `TELEOP_` prefix |
| `dora/operators/python/leader_node.py` | Leader arm operator; entry point is `main()` |
| `station/src-tauri/src/lib.rs` | Tauri Rust backend; `run()` initializes and registers commands |
| `station/src/main.tsx` | React entry point; mounts App to DOM |

**Configuration:**

| File | Purpose |
|------|---------|
| `api/config.py` | API settings (database URL, JWT secret, CORS origins, etc.) |
| `api/alembic.ini` | Alembic migration tool configuration |
| `station/vite.config.ts` | Vite frontend build configuration |
| `station/src-tauri/tauri.conf.json` | Tauri app metadata, window config, permissions |
| `dora/dataflows/*.yaml` | Dataflow definitions with operator configs and connections |

**Core Logic:**

| File | Purpose |
|------|---------|
| `api/routers/auth.py` | Authentication endpoints (login, refresh, me) |
| `api/routers/stations.py` | Station lifecycle (register, heartbeat, events, key rotation) |
| `api/routers/tasks.py` | Task CRUD operations |
| `api/services/auth_service.py` | JWT/password cryptography functions |
| `api/services/station_service.py` | Station registration and event processing workflows |
| `api/middleware/auth.py` | User authentication dependency; role enforcement |
| `api/middleware/station_auth.py` | Station signature verification (Ed25519) |
| `dora/operators/python/teleop_controller.py` | Control law implementation; transforms leader→follower |
| `teleop_ipc/ipc_protocol.py` | IPC message types (requests, responses, errors) |

**Data Models:**

| File | Purpose |
|------|---------|
| `api/models/user.py` | User (email, role, password hash) and Session (refresh tokens) tables |
| `api/models/station.py` | Station (name, public key, status) and StationEvent (audit log) tables |
| `api/models/task.py` | Task (job definition) and Model (ML model metadata) tables |
| `api/models/episode.py` | Episode (recorded data segment) table |
| `api/models/trial.py` | Trial (task execution attempt) table |
| `api/models/collection.py` | TaskCollection (grouped tasks) table |
| `api/models/upload.py` | DatasetUpload and QcResult (quality control) tables |

**Schemas (Request/Response):**

| File | Purpose |
|------|---------|
| `api/schemas/auth.py` | LoginRequest, TokenResponse, UserResponse |
| `api/schemas/station.py` | StationCreate, StationRegister, StationResponse, HeartbeatPayload |
| `api/schemas/task.py` | TaskCreate, TaskUpdate, TaskResponse |
| `teleop_ipc/ipc_protocol.py` | All IPC message types (AcquireLeaseRequest, StartRecordingRequest, etc.) |

**Testing:**

| File | Purpose |
|------|---------|
| `api/tests/` | Pytest test suites for API endpoints and services |
| `dora/tests/` | DORA-specific tests and fixtures |
| `api/scripts/seed_test_data.py` | Generate test users/stations/tasks in database |

## Naming Conventions

**Files:**

| Pattern | Example | Usage |
|---------|---------|-------|
| `{resource}_router` or `{resource}.py` (in routers/) | `auth.py`, `stations.py`, `tasks.py` | FastAPI endpoint groups |
| `{resource}_service.py` (in services/) | `auth_service.py`, `station_service.py` | Business logic modules |
| `{resource}.py` (in models/) | `user.py`, `station.py`, `task.py` | SQLAlchemy ORM models |
| `{resource}.py` (in schemas/) | `auth.py`, `station.py` | Pydantic validation schemas |
| `{node_name}_node.py` (in dora/operators/python/) | `leader_node.py`, `follower_node.py`, `teleop_controller.py` | DORA operators |
| `{workflow}_dataflow.yaml` or `{workflow}.yaml` (in dora/dataflows/) | `teleop.yaml`, `teleop_recording_bimanual.yaml` | Dataflow definitions |
| `{resource}_{operation}.py` (in scripts/) | `seed_test_data.py` | Utility scripts |

**Directories:**

| Pattern | Example | Usage |
|---------|---------|-------|
| `models/` | API models, ORM tables | Database schema definitions |
| `routers/` | Endpoint groups | REST endpoint organization |
| `schemas/` | Pydantic request/response | Input/output validation |
| `services/` | Business logic modules | Stateless business functions |
| `middleware/` | Auth, verification | Cross-cutting concerns |
| `operators/` | Dataflow nodes | Computational operators |
| `dataflows/` | Workflow definitions | Execution plans |
| `tests/` | Test suites | Unit and integration tests |
| `migrations/` | Alembic versions | Database schema evolution |

**Classes/Functions:**

| Pattern | Example | Usage |
|---------|---------|-------|
| `PascalCase` | `User`, `Station`, `TaskCreate`, `AcquireLeaseRequest` | Classes (models, schemas, exceptions) |
| `snake_case` | `get_current_user()`, `verify_password()`, `create_access_token()` | Functions |
| `UPPER_SNAKE_CASE` | `SAFE_POSITION`, `MAX_RETURN_VELOCITY` | Constants |
| `AsyncFunction` (implicit) | `async def login(...)`, `async def get_station(...)` | Async database/I/O operations |

## Where to Add New Code

**New Feature (e.g., Training Session Management):**

1. **API Layer:**
   - Create `api/models/training_session.py` for ORM model
   - Create `api/schemas/training_session.py` for request/response types
   - Create `api/routers/training_sessions.py` with CRUD endpoints
   - Create `api/services/training_service.py` for business logic
   - Register router in `api/main.py`: `app.include_router(training_sessions.router)`

2. **Database:**
   - Run migration: `alembic revision --autogenerate -m "Add training_session table"`
   - Review and customize generated migration in `api/migrations/versions/`

3. **Testing:**
   - Add `api/tests/test_training_sessions.py` with endpoint tests

**New Operator (e.g., IMU Sensor Reader):**

1. **Operator Code:**
   - Create `dora/operators/python/imu_node.py` with operator class
   - Implement `main()` entry point and event loop
   - Define inputs (e.g., `tick` from timer) and outputs (e.g., `imu_data`)

2. **Dataflow Integration:**
   - Add operator definition to relevant dataflow YAML in `dora/dataflows/`:
     ```yaml
     - id: imu
       path: ../operators/python/imu_node.py
       inputs:
         tick: dora/timer/millis/10
       outputs:
         - imu_data
     ```
   - Connect outputs to dependent operators via `inputs`

3. **Schema (if needed):**
   - Add PyArrow or Protobuf message schema in `dora/schemas/` if using custom types

4. **Testing:**
   - Create `dora/tests/test_imu_node.py` to test operator logic
   - Use dummy hardware in test dataflow

**New IPC Message Type:**

1. **Schema Definition:**
   - Add Pydantic class to `teleop_ipc/ipc_protocol.py` (request or response)
   - Example:
     ```python
     class StartCalibrationRequest(MessageBase):
         type: Literal["start_calibration"] = "start_calibration"
         duration_seconds: int = 30
     ```

2. **Update Union Types:**
   - Add class to `IpcRequest` and `IpcResponse` union types in same file

3. **Schema Export:**
   - Regenerate JSON schema: `python -m teleop_ipc.ipc_protocol --update`

4. **Consumer Implementation:**
   - Add handler in operator or station app that dispatches on message type

**New Component (Station UI):**

1. **React Component:**
   - Create `station/src/components/YourComponent.tsx` (use CamelCase)
   - Import in `station/src/App.tsx` and render

2. **Tauri Command (if backend needed):**
   - Add async function to `station/src-tauri/src/lib.rs`
   - Decorate with `#[tauri::command]`
   - Call from React via `await invoke("command_name", { args })`

3. **API Integration:**
   - Use `fetch()` or axios to call FastAPI endpoints
   - Pass JWT token in Authorization header

## Special Directories

**`api/migrations/versions/`:**
- Purpose: Alembic-managed database migration scripts
- Generated: Yes (via `alembic revision --autogenerate`)
- Committed: Yes (always commit migrations with schema changes)
- Pattern: `{timestamp}_{description}.py`

**`dora/dataflows/out/`:**
- Purpose: Generated operator build artifacts and compiled dataflows
- Generated: Yes (built by DORA CLI)
- Committed: No (add to `.gitignore` if not already)

**`dora/operators/rust/teleop_recorder/target/`:**
- Purpose: Rust compilation output (binaries, dependencies)
- Generated: Yes
- Committed: No (Rust convention, cargo handles)

**`station/dist/` and `station/node_modules/`:**
- Purpose: Built frontend assets and NPM packages
- Generated: Yes (via `npm install` and `npm run build`)
- Committed: No (listed in `.gitignore`)

**`api/.venv/` and `dora/.venv/`:**
- Purpose: Python virtual environments
- Generated: Yes
- Committed: No

**`station/src-tauri/gen/`:**
- Purpose: Tauri-generated Rust bindings and TypeScript types
- Generated: Yes (by Tauri CLI during build)
- Committed: No (or selectively, check `.gitignore`)

---

*Structure analysis: 2026-02-06*
