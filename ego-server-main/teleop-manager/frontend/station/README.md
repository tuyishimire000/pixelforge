# Teleop Manager Station

Tauri 2 desktop application for robot operators. Provides real-time camera feeds, teleoperation control, task-driven episode recording, and offline-first dataset uploads. Connects to Dora dataflows via Unix socket IPC and syncs with the central API.

## Tech Stack

**Frontend**: React 19, TypeScript, Zustand, Tailwind CSS 4, shadcn/ui (Verlet design system)
**Backend**: Tauri 2, Rust (tokio async runtime), ed25519-dalek, aws-sdk-s3
**Build**: Bun (package manager), Vite 7 (bundler)
**Local DB**: SQLite (tokio-rusqlite) — upload queue, offline API call buffer, episode records

## Quick Start

```bash
# From project root (after running setup.sh)
cd station
bun install
TELEOP_PROFILE=dev bun run tauri dev    # Full Tauri app in dev mode
```

Or start via the root orchestrator:
```bash
./dev.sh             # Starts all services including station
```

The station app launches as a native desktop window (1280x800, min 1024x700).

## Features

### Station Identity & Registration

On first launch, the station:
1. Generates an Ed25519 keypair (stored in OS keychain, with AES-256-GCM file fallback)
2. Computes a hardware fingerprint (MAC address + machine-uid + hostname)
3. Walks through a 3-step setup wizard:
   - Test API connection (`/health`)
   - Register station (TOFU — trust on first use)
   - Wait for admin approval

### Multi-Operator Authentication

- Per-operator session files (`{app_data}/sessions/{operator_id}.json`)
- JWT access + refresh token rotation
- Fast operator switching without disconnecting hardware
- Token expiry banner prompts re-login while allowing local operations
- Legacy single-operator session migration on first upgrade

### Dora Dataflow Connection

- Unix socket IPC client with auto-reconnect (exponential backoff, max 10s)
- Wire format: newline-delimited JSON outbound, length-prefixed (4-byte BE u32) JSON inbound
- Real-time status broadcasts at ~5Hz
- Camera frames at 30Hz (pull-based from frontend)
- Request correlation via message IDs

### Teleoperation Control

- Acquire/release exclusive hardware lease
- Enable/disable teleop (leader-follower mapping)
- Leader/follower connection status indicators
- Bimanual arm support with per-arm state
- Emergency stop (F1 shortcut, bypasses state management)

### Recording Workflow

Two modes:
- **Task recording**: Select a collection from the task queue — dataset path, task description, and episode index are auto-populated
- **Free recording**: Manual dataset name and task description

Workflow:
1. Acquire lease, enable teleop
2. Press Space to start recording (cameras + joint state stream to Dora recorder)
3. Live stats: frame count, duration, memory usage, encoding progress
4. Press Space to stop — episode finalizes in under 2 seconds
5. Episode auto-completes and queues for S3 upload

Episode index gap-filling: after deleting an episode, the next recording reuses the freed index.

### Upload & Sync

- **S3 multipart upload**: 5MB chunks during recording, 10MB chunks when idle
- **Concurrency**: 1 file while recording, 3 files when idle
- **SHA-256 manifest**: per-episode hash verification
- **SQLite queue**: survives app restarts, reconciles on startup
- **Offline buffering**: API calls queued in SQLite, drained automatically when online (30s interval)
- **Progress events**: per-chunk upload progress with transfer speed

### Episode Management

- Episode history (task-scoped or global view)
- Soft-delete: files move to `{dataset}/.trash/{stem}_{timestamp}/`
- 9-step deletion flow: block upload, cancel pending, move files, update metadata, sync to API, queue S3 deletion
- Trash manifest for future restoration

### Heartbeat & Connectivity

- 5-second heartbeat to API (station status, recording state, upload queue depth)
- 3 consecutive failures triggers offline mode
- Grey "Offline" badge in header, auto-recovery on reconnection

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| Space | Start/stop recording |
| Escape | Discard current recording |
| Ctrl+E | Toggle teleoperation |
| F1 | Emergency stop |

## Tauri Commands (42 total)

**Auth**: `initialize_auth`, `generate_identity`, `check_approval_status`, `operator_login`, `operator_logout`, `get_auth_state`, `get_cached_operators`, `switch_operator`

**Connection**: `connect_dora`, `disconnect_dora`, `get_dora_status`

**Lease**: `acquire_lease`, `release_lease`

**Camera**: `get_camera_frames`

**Teleop**: `enable_teleop`, `disable_teleop`, `emergency_stop`

**Recording**: `start_recording`, `stop_recording`, `discard_recording`

**Tasks**: `fetch_collections`, `get_task_details`, `select_task`, `clear_task_context`, `get_task_context`

**Upload Queue**: `get_upload_queue`, `get_upload_queue_depth`, `queue_episode_upload`, `cancel_upload`, `retry_failed_uploads`, `upload_dataset_meta`, `get_pending_sync_count`

**Episodes**: `finalize_episode`, `delete_episode`, `restore_episode`, `list_local_episodes`

**System**: `get_recording_path`, `get_disk_usage`, `get_connectivity`

## Zustand Stores

| Store | Purpose |
|-------|---------|
| `authStore` | Station auth state machine (unregistered → pending → registered → active) |
| `doraStore` | Connection, lease, recording, teleop state — updated at ~5Hz from Dora status |
| `taskStore` | Collections, task details, episode list, episode index management |
| `uploadStore` | Upload queue, per-episode progress, pending sync count |

## Tauri Events

| Event | Direction | Description |
|-------|-----------|-------------|
| `dora:status` | Rust → React | Dora status broadcast (~5Hz) |
| `camera:frames` | Rust → React | Camera frame updates |
| `upload:progress` | Rust → React | Per-chunk upload progress (file, bytes, speed) |
| `deletion:complete` | Rust → React | S3 deletion completed/failed |
| `connectivity:changed` | Rust → React | Online/offline state transition |

## Background Tasks

The Rust backend spawns 5 long-lived async tasks at startup:

1. **IPC Client** — Unix socket connection to Dora dataflow
2. **S3 Upload Loop** — polls SQLite queue every 5s, runs multipart uploads
3. **S3 Deletion Loop** — removes S3 objects after local episode deletion (10s interval)
4. **Heartbeat** — station status reporting to API (5s interval)
5. **Offline Sync Drain** — replays buffered API calls when online (30s interval)

## Storage Paths

| Path | Content |
|------|---------|
| `~/.local/share/com.verlet.station/` | App data directory |
| `{app_data}/identity_config.json` | Station ID, name, fingerprint, API URL |
| `{app_data}/teleop_queue.db` | SQLite database (WAL mode) |
| `{app_data}/sessions/{operator_id}.json` | Per-operator session files |
| `{app_data}/active_operator.txt` | Currently active operator ID |
| `{app_data}/.station_key_enc` | Keychain fallback (AES-256-GCM encrypted key) |
| `$RECORDER_DATASET_ROOT/{dataset}/` | LeRobot v2.1 dataset directories |
| `{dataset}/.trash/` | Soft-deleted episodes with manifests |

## Environment

The Tauri app loads the root `.env` file at startup via the `dotenvy` crate. Key variables:

- `RECORDER_DATASET_ROOT` — base path for dataset storage
- `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET` — S3 upload config

Default API URL: `http://localhost:8000`
Default IPC socket: `/tmp/dora-operator-station.sock`

## Development

```bash
bun run dev          # Vite dev server only (http://localhost:1420)
TELEOP_PROFILE=dev bun run tauri dev    # Full Tauri app with Rust backend + React frontend
bun run build        # Production build
```

Rust tests (from `src-tauri/`):
```bash
cargo test --lib     # Not `cargo test` — avoids PyO3 cdylib linking errors
```

## File Structure

```
station/
├── package.json                    # Bun deps, scripts
├── vite.config.ts                  # Vite 7 + React + Tailwind
├── src/
│   ├── main.tsx                    # Entry point
│   ├── App.tsx                     # Auth gate + routing
│   ├── stores/                     # Zustand stores (auth, dora, task, upload)
│   ├── hooks/                      # useDoraConnection, useCameraFrames, useKeyboardShortcuts
│   ├── components/
│   │   ├── setup-wizard.tsx        # 3-step station registration
│   │   ├── auth-gate.tsx           # Login/setup/dashboard routing
│   │   ├── task-list.tsx           # Priority-grouped collection cards
│   │   ├── task-recording-view.tsx # Full-screen recording mode
│   │   ├── camera-grid.tsx         # Dynamic camera layout
│   │   ├── recording-controls.tsx  # Start/stop/discard + live stats
│   │   ├── episode-history.tsx     # Episode list with upload indicators
│   │   ├── upload-summary.tsx      # Upload queue overview
│   │   ├── e-stop-button.tsx       # Emergency stop overlay
│   │   └── ui/                     # shadcn/ui primitives
│   └── lib/
│       ├── commands.ts             # TypeScript wrappers for Tauri commands
│       └── types.ts                # Shared type definitions
└── src-tauri/
    ├── Cargo.toml                  # Rust deps (Tauri 2, tokio, aws-sdk, ed25519)
    ├── tauri.conf.json             # Window config, CSP, bundle settings
    └── src/
        ├── lib.rs                  # App setup, background task spawning
        ├── state.rs                # Shared AppState
        ├── commands.rs             # 42 Tauri commands
        ├── ipc_client.rs           # Unix socket IPC client
        ├── ipc_protocol.rs         # IPC message types
        ├── s3_pusher.rs            # Multipart upload engine
        ├── offline_queue.rs        # SQLite persistence layer
        ├── offline_sync.rs         # Offline API call buffer
        ├── heartbeat.rs            # Connectivity detection
        ├── trash.rs                # Episode deletion & recovery
        ├── task_context.rs         # Task metadata for recordings
        ├── auth/                   # Multi-operator auth (state, sessions, login)
        ├── identity/               # Ed25519 keypair, fingerprint, keychain storage
        └── api_client/             # HTTP client with Ed25519 signing middleware
```
