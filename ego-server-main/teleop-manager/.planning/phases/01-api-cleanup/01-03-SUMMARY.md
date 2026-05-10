---
phase: 01-api-cleanup
plan: 03
subsystem: api
tags: [sync, offline, batch, ed25519, idempotency, station-auth]

# Dependency graph
requires:
  - phase: 01-api-cleanup/01
    provides: "Episode and DatasetUpload models with state machines and migrations"
  - phase: 01-api-cleanup/02
    provides: "Upload and QC routers registered in main.py; UploadCreate schema with idempotency_key"
provides:
  - "POST /api/v1/sync/push endpoint for batch offline sync"
  - "Idempotent create_episode (natural key), create_upload (DB unique constraint), update_episode operations"
  - "Station signature authentication pattern for machine-to-server endpoints"
affects: ["02a-station-core-shell", "03-upload-pipeline"]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Savepoint-based idempotency: db.begin_nested() + IntegrityError catch for duplicate-safe inserts"
    - "Body-parsed station auth: extract station_id from JSON body before verify_station_signature"

key-files:
  created:
    - api/routers/sync.py
    - api/tests/test_sync.py
  modified:
    - api/main.py

key-decisions:
  - "station_id in request body (not URL path) since sync is a cross-cutting endpoint, not station-scoped"
  - "Savepoint per create_upload for idempotency rollback without poisoning outer transaction"
  - "Natural key (collection_id + episode_index + station_id) for episode idempotency instead of separate idempotency_key column"

patterns-established:
  - "Sync operation handler pattern: individual async functions returning 'applied'/'skipped' with errors raised as exceptions"
  - "Batch endpoint pattern: per-operation error accumulation with single commit at end"

# Metrics
duration: 3min
completed: 2026-02-06
---

# Phase 1 Plan 3: Batch Sync Push Summary

**POST /api/v1/sync/push endpoint with station Ed25519 auth, idempotent batch operations (create/update episodes, create uploads), and per-operation error reporting**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-06T15:35:17Z
- **Completed:** 2026-02-06T15:37:50Z
- **Tasks:** 2
- **Files modified:** 3

## Accomplishments

- Batch sync push endpoint that accepts offline-queued station operations
- Station signature authentication (Ed25519) -- no JWT required for machine-to-server calls
- Idempotent handling: duplicate episodes skipped via natural key, duplicate uploads skipped via DB UNIQUE constraint with savepoint rollback
- Individual operation errors captured per-operation without aborting the batch
- 7 tests covering all operation types, idempotency, batch processing, and auth error paths

## Task Commits

Each task was committed atomically:

1. **Task 1: Create sync router with batch push endpoint** - `582b512` (feat)
2. **Task 2: Write tests for sync push endpoint** - `6a96777` (test)

## Files Created/Modified

- `api/routers/sync.py` - Batch sync push endpoint with station auth, operation handlers, Pydantic schemas
- `api/tests/test_sync.py` - 7 tests: create_episode, create_upload, idempotency, update_episode, batch, missing sig 403, invalid station 404
- `api/main.py` - Added sync router import and registration

## Decisions Made

- **station_id in body not URL:** Unlike the stations router where station_id is a path parameter, the sync endpoint extracts station_id from the JSON body. This is because sync is a cross-cutting endpoint, not a station-scoped resource.
- **Savepoint per create_upload:** Used `db.begin_nested()` before each create_upload to handle IntegrityError on duplicate idempotency_key without rolling back the entire transaction.
- **Natural key for episode idempotency:** Used (collection_id + episode_index + station_id) as the natural deduplication key for episodes rather than adding a separate idempotency_key column to the episodes table.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- Phase 1 (API Cleanup) is now complete: all 3 plans executed
- API surface is stable: CRUD for all entities, state machines, uploads, QC, and sync
- Ready for Phase 2a (Station Core Shell) which will consume these endpoints from the Tauri app

## Self-Check: PASSED

---
*Phase: 01-api-cleanup*
*Completed: 2026-02-06*
