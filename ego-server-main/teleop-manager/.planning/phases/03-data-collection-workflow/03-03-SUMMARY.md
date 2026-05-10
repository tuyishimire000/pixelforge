---
phase: 03-data-collection-workflow
plan: 03
subsystem: database
tags: [sqlite, tokio-rusqlite, offline-queue, wal, persistence]

# Dependency graph
requires:
  - phase: 02a-station-core-shell
    provides: Tauri AppState, lib.rs setup closure, Cargo.toml base dependencies
provides:
  - Local SQLite database initialized on app startup with WAL mode
  - upload_queue table with CRUD helpers for S3 upload persistence
  - pending_api_calls table with CRUD helpers for offline API call buffering
  - DbConnection available via AppState.get_db() for all background tasks
affects: [03-04 (S3 upload engine), 03-05 (offline sync), 03-06 (heartbeat), 03-07 (upload queue commands)]

# Tech tracking
tech-stack:
  added: [tokio-rusqlite 0.6, hex 0.4, walkdir 2, chrono 0.4]
  patterns: [tokio-rusqlite call pattern with explicit closure return types, Mutex<Option<Connection>> for lazy init]

key-files:
  created:
    - station/src-tauri/src/offline_queue.rs
  modified:
    - station/src-tauri/Cargo.toml
    - station/src-tauri/src/state.rs
    - station/src-tauri/src/lib.rs

key-decisions:
  - "Explicit rusqlite::Error return types on all call closures to avoid ambiguous From impls"
  - "DbConnection alias for tokio_rusqlite::Connection to keep state.rs imports clean"
  - "block_on in synchronous Tauri setup closure for async init_db"

patterns-established:
  - "tokio-rusqlite call pattern: conn.call(|conn| -> Result<T, rusqlite::Error> { ... }) with outer QueueError conversion"
  - "Lazy DB init: Mutex<Option<DbConnection>> set during setup, accessed via get_db() helper"

# Metrics
duration: 5min
completed: 2026-02-08
---

# Phase 03 Plan 03: Offline Queue SQLite Summary

**Local SQLite with WAL mode for upload queue and offline API call persistence via tokio-rusqlite**

## Performance

- **Duration:** 5 min
- **Started:** 2026-02-08T01:37:07Z
- **Completed:** 2026-02-08T01:41:48Z
- **Tasks:** 2
- **Files modified:** 4

## Accomplishments
- Created offline_queue.rs with init_db, WAL mode, and two-table schema (upload_queue + pending_api_calls)
- Implemented 10 CRUD helpers: 6 for upload queue, 4 for pending API calls
- Wired SQLite connection into AppState with get_db() accessor for all downstream consumers
- Database auto-created at `{app_data_dir}/teleop_queue.db` during Tauri setup

## Task Commits

Each task was committed atomically:

1. **Task 1: Add dependencies and create offline_queue.rs** - `a93f99a` (feat)
2. **Task 2: Wire SQLite connection into AppState and Tauri setup** - `afe0536` (feat)

## Files Created/Modified
- `station/src-tauri/src/offline_queue.rs` - SQLite init, upload queue CRUD, pending API calls CRUD, QueueError type
- `station/src-tauri/Cargo.toml` - Added tokio-rusqlite, hex, walkdir, chrono dependencies
- `station/src-tauri/src/state.rs` - Added db field to AppState, get_db() helper, DbConnection alias
- `station/src-tauri/src/lib.rs` - Added mod offline_queue, init_db call in setup closure

## Decisions Made
- Used explicit `-> std::result::Result<T, rusqlite::Error>` return types on all tokio-rusqlite closures because both `QueueError` and `tokio_rusqlite::Error` implement `From<rusqlite::Error>`, causing ambiguous type inference
- Used `tauri::async_runtime::block_on` in the synchronous setup closure to initialize the async `init_db`
- `tokio_rusqlite::Connection` aliased as `DbConnection` in state.rs for import clarity

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Fixed type inference ambiguity in tokio-rusqlite closures**
- **Found during:** Task 1 (offline_queue.rs compilation)
- **Issue:** `conn.call(|conn| { ... Ok(()) })` could not infer error type because both QueueError and tokio_rusqlite::Error implement From<rusqlite::Error>
- **Fix:** Added explicit return type annotations on every closure: `|conn| -> std::result::Result<T, rusqlite::Error> { ... }`
- **Files modified:** station/src-tauri/src/offline_queue.rs
- **Verification:** cargo check passes
- **Committed in:** a93f99a (Task 1 commit)

**2. [Rule 3 - Blocking] Added wildcard arm for non-exhaustive tokio_rusqlite::Error enum**
- **Found during:** Task 1 (From impl for QueueError)
- **Issue:** `tokio_rusqlite::Error` is `#[non_exhaustive]`, requiring a wildcard match arm
- **Fix:** Added `_ => QueueError::ConnectionClosed` fallback arm
- **Files modified:** station/src-tauri/src/offline_queue.rs
- **Verification:** cargo check passes
- **Committed in:** a93f99a (Task 1 commit)

---

**Total deviations:** 2 auto-fixed (2 blocking)
**Impact on plan:** Both fixes required for compilation. No scope creep.

## Issues Encountered
None beyond the blocking compilation issues documented above.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- SQLite foundation complete for upload queue persistence (Plan 04: S3 upload engine)
- SQLite foundation complete for offline API call buffering (Plan 05: offline sync)
- get_db() accessor ready for heartbeat task (Plan 06) and upload queue commands (Plan 07)

## Self-Check: PASSED

---
*Phase: 03-data-collection-workflow*
*Completed: 2026-02-08*
