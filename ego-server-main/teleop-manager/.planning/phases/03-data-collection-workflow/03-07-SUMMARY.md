---
phase: 03-data-collection-workflow
plan: 07
subsystem: ui
tags: [zustand, tauri, s3, upload, progress, sqlite]

# Dependency graph
requires:
  - phase: 03-03
    provides: "SQLite offline queue (upload_queue + pending_api_calls tables)"
  - phase: 03-05
    provides: "S3 multipart upload engine emitting upload:progress events"
provides:
  - "Zustand uploadStore with real-time progress from Tauri events"
  - "Per-episode upload-indicator component"
  - "Global upload-summary sidebar panel"
  - "Tauri commands for queue CRUD (get, enqueue, cancel, depth, sync count)"
affects: [03-08, 03-09]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Module-level cleanup handles for Tauri event listeners (outside Zustand to avoid re-renders)"
    - "Derived selectors exported as standalone functions for granular subscription"

key-files:
  created:
    - "station/src/stores/uploadStore.ts"
    - "station/src/components/upload-indicator.tsx"
    - "station/src/components/upload-summary.tsx"
  modified:
    - "station/src-tauri/src/commands.rs"
    - "station/src-tauri/src/lib.rs"
    - "station/src-tauri/src/offline_queue.rs"
    - "station/src/lib/tauri.ts"

key-decisions:
  - "get_all_uploads added to offline_queue for full-queue UI visibility (not just pending/in_progress)"
  - "Cancel restricted to pending/failed status only -- in_progress uploads must complete or be cleaned by S3 lifecycle"
  - "Module-level _unlistenFn and _pollInterval instead of Zustand state to prevent re-render on listener setup"
  - "10-second poll interval for queue refresh (balances freshness vs SQLite load)"

patterns-established:
  - "Upload event pattern: listen() at module scope, store cleanup in dispose()"
  - "Derived selectors as named exports: selectUploading, selectPending, etc."

# Metrics
duration: 3min
completed: 2026-02-08
---

# Phase 3 Plan 7: Upload Queue UI Summary

**Zustand uploadStore with Tauri event listener for real-time S3 progress, per-episode upload badges, and global upload summary sidebar panel**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-08T01:55:56Z
- **Completed:** 2026-02-08T01:59:53Z
- **Tasks:** 2
- **Files modified:** 7

## Accomplishments
- Upload queue Tauri commands expose full CRUD (get, enqueue, cancel, depth, sync count) to the frontend
- uploadStore tracks queue state with 10-second polling and real-time progress from upload:progress events
- Per-episode upload-indicator shows status badge (queued/uploading/uploaded/failed) with mini progress bar and transfer speed
- Global upload-summary panel shows queue depth, active upload with progress bar and speed, failed count, and pending syncs

## Task Commits

Each task was committed atomically:

1. **Task 1: Add upload queue Tauri commands and frontend wrappers** - `8edaf75` (feat)
2. **Task 2: Create uploadStore and upload UI components** - `6b34608` (feat)

## Files Created/Modified
- `station/src/stores/uploadStore.ts` - Zustand store for upload queue state and progress tracking
- `station/src/components/upload-indicator.tsx` - Per-episode upload status badge with mini progress bar
- `station/src/components/upload-summary.tsx` - Global upload summary panel for sidebar
- `station/src-tauri/src/commands.rs` - Added 5 upload queue Tauri commands
- `station/src-tauri/src/lib.rs` - Registered new commands in generate_handler
- `station/src-tauri/src/offline_queue.rs` - Added get_all_uploads for full queue visibility
- `station/src/lib/tauri.ts` - Added UploadQueueItem, UploadProgressEvent types, command wrappers, UPLOAD_PROGRESS event

## Decisions Made
- Added `get_all_uploads` to offline_queue.rs because `get_pending_uploads` only returns pending/in_progress -- the UI needs all statuses for episode indicators
- Cancel operation restricted to pending/failed status -- in_progress uploads should not be interrupted mid-multipart
- Event listener and poll interval stored as module-level variables outside Zustand to avoid unnecessary re-renders when setting up listeners
- 10-second poll interval chosen to balance freshness of queue state against SQLite read load

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing Critical] Added get_all_uploads to offline_queue**
- **Found during:** Task 1 (adding Tauri commands)
- **Issue:** Plan referenced `get_pending_uploads()` for `get_upload_queue` command, but that function only returns pending/in_progress items. The frontend needs all statuses (completed, failed) for upload-indicator badges.
- **Fix:** Added `get_all_uploads()` function that queries all rows from upload_queue
- **Files modified:** station/src-tauri/src/offline_queue.rs
- **Verification:** cargo check passes
- **Committed in:** 8edaf75 (Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 missing critical)
**Impact on plan:** Essential for correct UI display. No scope creep.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- Upload UI layer complete, ready for integration into episode history views (Plan 08)
- uploadStore.initialize() must be called from App.tsx or a layout component to start listening
- upload-summary can be placed in any sidebar layout
- upload-indicator takes an episodeId prop for per-episode status display

## Self-Check: PASSED

---
*Phase: 03-data-collection-workflow*
*Completed: 2026-02-08*
