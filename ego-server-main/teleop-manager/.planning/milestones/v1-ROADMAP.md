# Milestone v1: Full Data Collection Pipeline

**Status:** SHIPPED 2026-02-11
**Phases:** 0-7 (Phase 4 deferred)
**Total Plans:** 60

## Overview

Deliver a complete data collection pipeline: an operator sits at a station, opens the Tauri app, connects to the running Dora dataflow, views cameras, controls the robot, records demonstration episodes for assigned tasks, and has those episodes tracked and uploaded to MinIO without friction. The roadmap moves from API completeness (Phase 1) through local robot control (Phase 2a) to API-integrated identity and auth (Phase 2b) to the full task-driven recording and upload workflow (Phase 3). Phases 0 (IPC/test infra) and 1 (API) are largely complete from prior work; the greenfield effort begins at Phase 2a.

## Phases

### Phase 0: IPC & Test Infrastructure

**Goal**: IPC protocol contract is validated with golden fixtures, CI catches schema drift, and simulation testing works end-to-end
**Depends on**: Nothing (foundation)
**Plans**: Prior work (~90% complete)

**Details:**
- Golden JSON fixtures for all 18 IPC message types with round-trip tests
- CI schema drift detection between Python Pydantic models and JSON schema
- Dummy camera and robot nodes for simulation testing
- `test_full_stack.yaml` end-to-end dataflow without hardware

### Phase 1: API Cleanup

**Goal**: The FastAPI backend has a complete, migration-managed schema and exposes all endpoints the station app will need
**Depends on**: Phase 0
**Plans**: 3 plans

Plans:
- [x] 01-01: Alembic env.py fix and initial migration generation
- [x] 01-02: Upload, QC, and trial PATCH routers with schemas and tests
- [x] 01-03: Batch sync push endpoint with station auth and tests

**Details:**
- Alembic migrations for all 12 database models
- CRUD routers for dataset_uploads and qc_results
- PATCH endpoint for trials
- POST /api/v1/sync/push for offline batch sync with Ed25519 station auth

### Phase 2a: Station Core Shell

**Goal**: An operator can launch the Tauri app, connect to a running Dora dataflow, see live camera feeds, control teleoperation, and record episodes -- all locally without API dependency
**Depends on**: Phase 1
**Plans**: 10 plans

Plans:
- [x] 02a-01: Verlet design system setup (shadcn/Vite adaptation, theme tokens, fonts, dark mode)
- [x] 02a-02: Zustand state architecture and Tauri command bridge
- [x] 02a-03: Rust IPC client (Unix socket, dual wire format, auto-reconnect)
- [x] 02a-04: Connection UI, Tauri commands, and lease management
- [x] 02a-05: Camera streaming pipeline (pull-based invoke, rAF, 2x2 grid)
- [x] 02a-06: Teleop controls and emergency stop
- [x] 02a-07: Recording controls, status display, and keyboard shortcuts
- [x] 02a-08: Disk usage monitor and final integration checkpoint
- [x] 02a-09: Gap closure: socket path alignment and Tauri version fix
- [x] 02a-10: Gap closure: lease acquisition UI, auto-acquire feedback, manual acquire/release

**Details:**
- Verlet frosted-glass design system with shadcn components adapted for Vite/Tauri
- Zustand state store with slices for connection, lease, recording, teleop, cameras
- Rust Unix socket IPC client with dual wire format and auto-reconnect
- Live 2x2 camera grid with pull-based frame delivery at 10-15fps
- Teleop enable/disable, emergency stop, lease management
- Recording start/stop/discard with real-time frame count, duration, encoding progress
- Keyboard shortcuts (Space, Escape, Ctrl+E, F1)
- Disk usage monitor with 90%/95% threshold warnings

### Phase 2b: Station Identity & Auth

**Goal**: The station has a cryptographic identity, can authenticate with the central API, and operators can log in to access their assigned work
**Depends on**: Phase 2a, Phase 1
**Plans**: 6 plans

Plans:
- [x] 02b-01: API approval_status migration and admin approve endpoint
- [x] 02b-02: Rust identity module (Ed25519 keypair, hardware fingerprint, keychain storage)
- [x] 02b-03: Rust API client with signing middleware and auth state machine
- [x] 02b-04: Rust auth Tauri commands, session persistence, and recording gate
- [x] 02b-05: React authStore, auth gate, and setup wizard
- [x] 02b-06: React operator badge, login form, token expiry banner, and verification

**Details:**
- Ed25519 keypair generation with OS keychain storage (keyring crate, AES-256-GCM fallback)
- Hardware fingerprint (SHA-256 of machine-id + MAC + disk serial)
- TOFU registration with API, X-Station-Signature on all requests
- Four-state auth machine (Unregistered → PendingApproval → Approved → OperatorLoggedIn)
- Operator login with JWT, refresh token persistence, session restore on restart
- Setup wizard, operator badge dropdown, token expiry banner

### Phase 3: Data Collection Workflow

**Goal**: An operator can see assigned tasks, record task-driven episodes with auto-filled parameters, and have completed episodes uploaded to MinIO -- including when offline
**Depends on**: Phase 2b, Phase 2a
**Plans**: 11 plans

Plans:
- [x] 03-01: MinIO infrastructure setup and bucket configuration with lifecycle policy
- [x] 03-02: Rust API client extensions (collection/episode/upload/heartbeat/sync types and methods)
- [x] 03-03: Local SQLite database with tokio-rusqlite (upload queue and offline API call persistence)
- [x] 03-04: Task queue fetch, taskStore, task list UI, and IPC set_task_context
- [x] 03-05: S3 multipart upload engine (aws-sdk-s3, manifest, progress, retry, throttling)
- [x] 03-06: Task selection view, setup instructions, episode counter, and review screen
- [x] 03-07: Upload queue commands, uploadStore, upload indicators, and upload summary panel
- [x] 03-08: Episode history, metadata push, upload queueing, and delete capability
- [x] 03-09: Heartbeat, offline sync drain, connectivity badge, and integration checkpoint
- [x] 03-10: Gap closure: SQLite episode persistence (episodes table, CRUD, startup cache)
- [x] 03-11: Gap closure: Remove review overlay, compact episode rows, wire upload UI, refresh progress

**Details:**
- MinIO setup with lifecycle policy for orphaned multipart uploads
- S3 multipart upload with per-file SHA-256 manifest, progress tracking, auto-retry
- Task queue UI with collection name, description, progress, priority
- Task selection pre-fills recording parameters via IPC
- Episode history with duration, frame count, status
- SQLite persistence for upload queue and offline API calls
- Background heartbeat every 5s with station status
- Offline resilience: record without API, queue locally, drain on reconnect

### Phase 3.1: Episode Naming Consistency & Upload Robustness (INSERTED)

**Goal**: Establish a single source of truth for episode indexing across the recorder, frontend, SQLite, and API -- and harden the upload pipeline so that failed/partial uploads are detected and retried correctly
**Depends on**: Phase 3
**Plans**: 7 plans

Plans:
- [x] 03.1-01: Rust backend: episode finalization path fix, idempotency, upload pipeline hardening
- [x] 03.1-02: API: PostgreSQL unique constraint on episodes
- [x] 03.1-03: Frontend: completeEpisode race fix, counter sync from SQLite, display numbering
- [x] 03.1-04: Gap closure: Fix episode counter accuracy and task card progress
- [x] 03.1-05: Gap closure: Async video finalization (background-threaded Python + parallel Rust camera encoding)
- [x] 03.1-06: UAT gap closure: Fix display counts to use episodes.length
- [x] 03.1-07: UAT gap closure: Recorder rebuild detection + upload failure recovery on startup

**Details:**
- Filesystem-authoritative episode indexing (max(parquet files) + 1)
- Partial unique index (collection_id, episode_index, station_id WHERE status != 'discarded')
- Multipart abort on failure, startup reconciliation against MinIO state
- Streaming video encoding (ffmpeg per camera, JPEG piped during recording, <2s finalize)
- Concurrent episode finalization via background threads

### Phase 4: Dora Dataflow Lifecycle (DEFERRED)

**Goal**: The Tauri app discovers connected hardware, generates Dora dataflow YAML, manages the Dora process lifecycle, and produces correct recording metadata
**Depends on**: Phase 2a, Phase 3
**Plans**: 10 plans (not started)
**Status**: Deferred — requires physical hardware (CAN interfaces, USB/CSI cameras)

### Phase 5: Multi-Operator Auth

**Goal**: Stations support multiple operators with fast switching -- cached operator list, per-user token refresh, and session handoff with recording guard
**Depends on**: Phase 2b
**Plans**: 3 plans (2 complete, 1 cosmetic gap)

Plans:
- [x] 05-01: Multi-session storage, switch operator command, updated login/logout
- [x] 05-02: Operator picker UI, authStore actions, switch UX
- [ ] 05-03: Gap closure: Fix operator badge dropdown styling (cosmetic)

**Details:**
- Per-operator JSON session files with LRU eviction (max 10)
- Fast token-refresh login from cached operator cards
- Session handoff with recording guard (closes recording before switch)
- Legacy session.json auto-migration

### Phase 6: Manager Dashboard

**Goal**: Bun SPA dashboard for task creation, collection assignment, station approval, QC review, upload monitoring
**Depends on**: Phase 3, Phase 2b
**Plans**: 16 plans

Plans:
- [x] 06-01: API gap fill: user CRUD, station events, dashboard overview, activity feed, upload retry
- [x] 06-02: Bun SPA scaffold, Verlet design system, shadcn components, theme setup
- [x] 06-03: Auth layer: API client with JWT, TanStack Query, login page
- [x] 06-04: App shell: sidebar navigation, top bar, DataTable component
- [x] 06-05: Dashboard overview: stats cards, activity feed, WebSocket hook
- [x] 06-06: Task management: list, detail panel, 4-step creation wizard
- [x] 06-07: Collection management: list, status transitions, assignment, bulk assign
- [x] 06-08: Station fleet: status dots, approval, tabbed detail
- [x] 06-09: QC review: queue, side-by-side review with proxy video, batch mode
- [x] 06-10: Upload monitoring: station summary cards, drill-down, retry
- [x] 06-11: User management: list, approval workflow, detail, create
- [x] 06-12: Integration pass: cross-cutting polish, error/empty/loading states
- [x] 06-13: API: self-registration endpoint, user approval_status migration, QC presigned URL
- [x] 06-14: Gap closure: activity feed overflow fix + created_at in API schemas
- [x] 06-15: Gap closure: wire station upload pipeline to PostgreSQL dataset_uploads
- [x] 06-16: Gap closure: many-to-many collection-operator assignment with DataTable bulk assign

**Details:**
- Bun + React 19 + TypeScript + Tailwind v4 + Verlet/shadcn design system
- TanStack Query for data fetching, WebSocket for live updates
- Full task CRUD with 4-step creation wizard (objects, setup notes, robot config)
- Collection lifecycle management with status transitions and bulk operator assignment
- Station fleet monitoring with heartbeat-based status, approval workflow
- QC review queue with side-by-side video viewer, batch approve/reject
- Upload monitoring with per-station summaries, drill-down, retry
- User management with approval workflow and activity tracking

### Phase 7: Perfect Onboarding for Devs

**Goal**: A new developer can clone the repo, run `bash setup.sh && ./dev.sh`, and have a fully working local environment
**Depends on**: Phase 6
**Plans**: 5 plans

Plans:
- [x] 07-01: Harden setup.sh: fix || true on imports, PATH re-export, sed safety, FFmpeg check
- [x] 07-02: Harden dev.sh: fix kill_service boolean, wait_for_port checking, subshell errors
- [x] 07-03: Harden api/dev.sh: fix ERRORS++ crash, import check, regex validation, seed idempotency
- [x] 07-04: Harden dora/setup.sh and reset.sh: fix help extraction, errors++, eval safety
- [x] 07-05: README: prerequisites table, known gotchas, troubleshooting section

**Details:**
- Fixed 24 bugs across 5 shell scripts (silent failures, set -e crashes, missing checks)
- Added progress spinners for long-running operations
- Idempotent seeding with get_or_create pattern
- Comprehensive README with prerequisites table, PYTHONPATH gotcha, troubleshooting guide

---

## Milestone Summary

**Decimal Phases:**
- Phase 3.1: Episode Naming Consistency & Upload Robustness (inserted after Phase 3 for urgent indexing/upload fixes)

**Key Decisions:**
- Verlet design system over daisyUI (premium frosted-glass aesthetic, shadcn ecosystem)
- Split Phase 2 into 2a (local shell) and 2b (auth) to reduce risk
- MinIO over NAS for dataset storage (S3 multipart with per-chunk integrity)
- Simulation-first development (test_full_stack.yaml, no hardware needed)
- Bun SPA for dashboard (not Next.js — simpler for internal tool)
- LeRobot v2.1 output with v3.0 conversion step (not updating recorder natively)
- Streaming video encoding (ffmpeg per camera, pipe during recording)
- Filesystem-authoritative episode indexing (max parquet + 1)
- Per-operator JSON session files (not SQLite, matches existing pattern)
- PUT-style collection-operator assignment (idempotent bulk replace)

**Issues Resolved:**
- Episode counter drift between frontend, SQLite, and API
- Upload failure recovery and multipart abort cleanup
- Shell script silent failures (24 bugs across 5 scripts)
- Camera streaming memory leak (pull-based instead of push-based)
- Orphaned episode-review.tsx dead code

**Issues Deferred:**
- Phase 4: Dora Dataflow Lifecycle (needs physical hardware — CAN, cameras)
- Plan 05-03: Operator badge dropdown styling (cosmetic)
- QC UAT tests 18-21 (no QC data for testing)
- Upload UAT tests 23-24 (need live data validation)

**Technical Debt Incurred:**
- Phase 4 entirely unimplemented (operators must manually start Dora via CLI)
- QC and upload dashboard features lack runtime validation
- Old recordings (pre-streaming-encoder) have incompatible parquet schema — cannot be converted

---

_For current project status, see .planning/ROADMAP.md_
