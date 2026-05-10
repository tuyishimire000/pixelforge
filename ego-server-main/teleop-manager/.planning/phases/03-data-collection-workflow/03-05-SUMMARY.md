---
phase: 03-data-collection-workflow
plan: 05
subsystem: upload
tags: [s3, minio, multipart-upload, sha256, background-task, tokio, aws-sdk]

# Dependency graph
requires:
  - phase: 03-01
    provides: MinIO docker-compose deployment and bucket setup
  - phase: 03-03
    provides: SQLite upload queue schema and CRUD operations
provides:
  - Background S3 multipart upload engine (s3_pusher.rs)
  - SHA-256 episode manifest computation
  - Per-chunk upload progress events to frontend
  - Recording-aware upload throttling
  - Exponential backoff retry logic (max 10 attempts)
affects: [03-06, 03-07, 03-08, 03-09]

# Tech tracking
tech-stack:
  added: [aws-sdk-s3, aws-config, aws-smithy-types]
  patterns: [background-tokio-task, spawn-blocking-for-io, multipart-upload, per-chunk-progress-events]

key-files:
  created:
    - station/src-tauri/src/s3_pusher.rs
  modified:
    - station/src-tauri/Cargo.toml
    - station/src-tauri/src/lib.rs

key-decisions:
  - "S3 config from environment variables (MINIO_ENDPOINT, MINIO_ACCESS_KEY, etc.) with sensible defaults"
  - "force_path_style(true) required for MinIO compatibility"
  - "SHA-256 computed in spawn_blocking to avoid blocking tokio runtime"
  - "Manifest stored in SQLite for crash recovery on retry"
  - "manifest.json uploaded alongside episode files for verification"
  - "Backoff: min(60s, 2^attempt * 2s) + 0-1000ms jitter"

patterns-established:
  - "Background upload loop: poll SQLite queue every 5s, process items, update status"
  - "Per-chunk progress events via tauri::Emitter with upload:progress event name"
  - "Recording-aware throttling: check is_recording flag, adjust concurrency/chunk size"

# Metrics
duration: 4min
completed: 2026-02-08
---

# Phase 3 Plan 5: S3 Upload Engine Summary

**Background S3 multipart upload engine with SHA-256 manifests, per-chunk progress events, and recording-aware throttling using aws-sdk-s3**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-08T01:47:17Z
- **Completed:** 2026-02-08T01:51:29Z
- **Tasks:** 2
- **Files modified:** 3

## Accomplishments
- Built complete S3 multipart upload pipeline reading from SQLite queue
- SHA-256 manifest computed per episode in spawn_blocking (non-blocking tokio)
- Per-chunk upload progress events emitted to frontend via Tauri events
- Recording-aware throttling: 1 file/5MB during recording, 3 files/10MB when idle
- Exponential backoff retry with jitter, max 10 attempts before permanent failure
- Upload loop spawned as background tokio task in lib.rs setup

## Task Commits

Each task was committed atomically:

1. **Task 1: Add S3 SDK dependencies** - `f37da8b` (chore)
2. **Task 2: Create s3_pusher.rs background upload engine** - `93145c4` (feat)

## Files Created/Modified
- `station/src-tauri/Cargo.toml` - Added aws-sdk-s3, aws-config, aws-smithy-types dependencies
- `station/src-tauri/src/s3_pusher.rs` - Complete background S3 upload engine: client config, manifest, multipart upload, progress events, retry, throttling
- `station/src-tauri/src/lib.rs` - Added mod s3_pusher and spawned upload loop in setup

## Decisions Made
- S3 config sourced from environment variables with defaults matching docker-compose.minio.yml
- force_path_style(true) is critical for MinIO (virtual-hosted style does not work)
- SHA-256 hashing runs in spawn_blocking to avoid blocking the tokio runtime on file I/O
- Manifest is persisted to SQLite so crash recovery can skip re-computation
- manifest.json is uploaded alongside episode files for server-side integrity verification
- Backoff formula: min(60s, 2^attempt * 2s) + random 0-1000ms jitter

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Added Deserialize derive and tauri::Emitter import**
- **Found during:** Task 2 (cargo check)
- **Issue:** EpisodeManifest/ManifestEntry needed Deserialize for serde_json::from_str when parsing stored manifest; tauri::Emitter trait not in scope for app_handle.emit()
- **Fix:** Added Deserialize derive to both structs, imported tauri::Emitter
- **Files modified:** station/src-tauri/src/s3_pusher.rs
- **Verification:** cargo check passes cleanly
- **Committed in:** 93145c4 (part of Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking)
**Impact on plan:** Minor type/import fixes needed for compilation. No scope creep.

## Issues Encountered
None

## User Setup Required
None - S3 config uses environment variables with defaults matching the MinIO docker-compose from 03-01.

## Next Phase Readiness
- S3 upload engine is ready to process queued uploads
- Requires 03-04 (episode recording to local disk) to produce episodes for the queue
- Frontend can listen to "upload:progress" events for real-time upload status
- Upload queue CRUD from 03-03 provides the interface for enqueuing new uploads

## Self-Check: PASSED

---
*Phase: 03-data-collection-workflow*
*Completed: 2026-02-08*
