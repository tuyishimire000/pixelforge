# Requirements Archive: v1 Full Data Collection Pipeline

**Archived:** 2026-02-11
**Status:** SHIPPED

This is the archived requirements specification for v1.
For current requirements, see `.planning/REQUIREMENTS.md` (created for next milestone).

---

## v1 Requirements

Requirements for Milestone 1: Full data collection pipeline.

### API Cleanup

- [x] **API-01**: Alembic migration files generated for all 12 database models
- [x] **API-02**: CRUD router for dataset_uploads (create, update progress/status, list by station, summary)
- [x] **API-03**: CRUD router for qc_results (create, update status, list pending reviews)
- [x] **API-04**: PATCH endpoint for trials (update result, metrics, intervention data)
- [x] **API-05**: POST /api/v1/sync/push endpoint for offline station batch sync

### Connection & IPC

- [x] **CONN-01**: Rust Unix socket IPC client with dual wire format (newline JSON out, length-prefixed JSON in)
- [x] **CONN-02**: Auto-reconnect with exponential backoff (1s to 30s max) and health monitoring
- [x] **CONN-03**: Request/response correlation via HashMap of oneshot channels
- [x] **CONN-04**: Control lease acquisition on connect with lease status tracking
- [x] **CONN-05**: Connection status indicator in UI (connected/reconnecting/disconnected)

### Robot Control

- [x] **CTRL-01**: Teleop enable/disable toggle with visual feedback (tracking error, leader/follower status)
- [x] **CTRL-02**: Emergency stop button -- large, always-visible, functional even during IPC degradation
- [x] **CTRL-03**: Lease-aware UI -- read-only banner when lease held by another client

### Camera Display

- [x] **CAM-01**: Live 2x2 camera grid (wrist_left, wrist_right, env1, env2) from IPC camera broadcasts
- [x] **CAM-02**: Latest-frame-only buffer in Rust with display-rate throttling (15-30fps to React)
- [x] **CAM-03**: Backpressure handling -- dropped frames over queued frames, no memory leak

### Recording

- [x] **REC-01**: Start/stop/discard recording controls with clear state display (idle/recording/finalizing)
- [x] **REC-02**: Real-time recording status: frame count, duration, memory usage, encoding progress
- [x] **REC-03**: Task-driven recording -- pre-fill dataset_path, task_description, cameras, episode_index from selected collection
- [x] **REC-04**: Episode counter display ("Recording episode 12 of 50") with auto-increment
- [x] **REC-05**: Episode history list for current collection with duration, frame count, status
- [x] **REC-06**: Keyboard shortcuts for recording flow (Space=toggle, Escape=discard, Ctrl+E=teleop, F1=e-stop)

### Station Identity & Auth

- [x] **AUTH-01**: Ed25519 keypair generation on first launch via ed25519-dalek
- [x] **AUTH-02**: Hardware fingerprint computation (SHA-256 of machine-id + MAC + disk serial)
- [x] **AUTH-03**: Private key storage in OS keychain (keyring crate) or encrypted local file
- [x] **AUTH-04**: TOFU registration with API (POST /api/v1/stations/register)
- [x] **AUTH-05**: X-Station-Signature header on all API requests
- [x] **AUTH-06**: Operator login with email/password, JWT stored securely
- [x] **AUTH-07**: Session persistence across app restarts via refresh token

### Task Management

- [x] **TASK-01**: Fetch assigned collections from API (GET /api/v1/my/collections)
- [x] **TASK-02**: Task queue view showing name, description, progress, priority, due date, status
- [x] **TASK-03**: Task selection pre-fills recording parameters via set_task_context IPC command
- [x] **TASK-04**: Task setup instructions display (objects_list, setup_notes from task template)
- [x] **TASK-05**: Episode metadata push to API after each recording completes

### Data Upload

- [x] **UPLD-01**: S3 multipart upload to MinIO via aws-sdk-s3 crate in background Tokio task
- [x] **UPLD-02**: Per-file SHA-256 manifest computation before upload
- [x] **UPLD-03**: Upload registration with API (POST /api/v1/dataset-uploads) with manifest
- [x] **UPLD-04**: Progress tracking with per-episode progress bar and transfer speed
- [x] **UPLD-05**: Upload queue persisted in local SQLite (survives app restart)
- [x] **UPLD-06**: Auto-retry with exponential backoff on upload failure
- [x] **UPLD-07**: MinIO infrastructure setup and configuration with lifecycle policy for orphaned parts

### UI & Design

- [x] **UI-01**: Verlet design system integration -- shadcn components adapted for Vite/Tauri
- [x] **UI-02**: Verlet theme tokens (frosted-glass, pink accent, DM Sans/DM Serif Display/JetBrains Mono fonts)
- [x] **UI-03**: Light/dark/system theme switcher persisted across restarts
- [x] **UI-04**: Zustand state store with slices for connection, lease, recording, teleop, cameras
- [x] **UI-05**: Tauri command handlers bridging React frontend to Rust IPC client

### Operations

- [x] **OPS-01**: Offline operation mode -- recording works without API connectivity
- [x] **OPS-02**: Local SQLite queue for pending API calls, drained on reconnect
- [x] **OPS-03**: Background signed heartbeat every 5s with station status payload
- [x] **OPS-04**: Disk usage monitor with warning at 90% and critical alert at 95%
- [x] **OPS-05**: Fleet versioning in heartbeat (app_version, dora_version, recorder_version)

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| API-01 | Phase 1 | Complete |
| API-02 | Phase 1 | Complete |
| API-03 | Phase 1 | Complete |
| API-04 | Phase 1 | Complete |
| API-05 | Phase 1 | Complete |
| CONN-01 | Phase 2a | Complete |
| CONN-02 | Phase 2a | Complete |
| CONN-03 | Phase 2a | Complete |
| CONN-04 | Phase 2a | Complete |
| CONN-05 | Phase 2a | Complete |
| CTRL-01 | Phase 2a | Complete |
| CTRL-02 | Phase 2a | Complete |
| CTRL-03 | Phase 2a | Complete |
| CAM-01 | Phase 2a | Complete |
| CAM-02 | Phase 2a | Complete |
| CAM-03 | Phase 2a | Complete |
| REC-01 | Phase 2a | Complete |
| REC-02 | Phase 2a | Complete |
| REC-06 | Phase 2a | Complete |
| UI-01 | Phase 2a | Complete |
| UI-02 | Phase 2a | Complete |
| UI-03 | Phase 2a | Complete |
| UI-04 | Phase 2a | Complete |
| UI-05 | Phase 2a | Complete |
| OPS-04 | Phase 2a | Complete |
| AUTH-01 | Phase 2b | Complete |
| AUTH-02 | Phase 2b | Complete |
| AUTH-03 | Phase 2b | Complete |
| AUTH-04 | Phase 2b | Complete |
| AUTH-05 | Phase 2b | Complete |
| AUTH-06 | Phase 2b | Complete |
| AUTH-07 | Phase 2b | Complete |
| TASK-01 | Phase 3 | Complete |
| TASK-02 | Phase 3 | Complete |
| TASK-03 | Phase 3 | Complete |
| TASK-04 | Phase 3 | Complete |
| TASK-05 | Phase 3 | Complete |
| REC-03 | Phase 3 | Complete |
| REC-04 | Phase 3 | Complete |
| REC-05 | Phase 3 | Complete |
| UPLD-01 | Phase 3 | Complete |
| UPLD-02 | Phase 3 | Complete |
| UPLD-03 | Phase 3 | Complete |
| UPLD-04 | Phase 3 | Complete |
| UPLD-05 | Phase 3 | Complete |
| UPLD-06 | Phase 3 | Complete |
| UPLD-07 | Phase 3 | Complete |
| OPS-01 | Phase 3 | Complete |
| OPS-02 | Phase 3 | Complete |
| OPS-03 | Phase 3 | Complete |
| OPS-05 | Phase 3 | Complete |

**Coverage:**
- v1 requirements: 51 total
- Satisfied: 51
- Dropped: 0

---

## Milestone Summary

**Shipped:** 51 of 51 v1 requirements
**Adjusted:** None — all requirements delivered as originally specified
**Dropped:** None

---
*Archived: 2026-02-11 as part of v1 milestone completion*
