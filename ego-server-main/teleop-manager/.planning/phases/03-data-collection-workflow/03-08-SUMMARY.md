---
phase: 03-data-collection-workflow
plan: 08
subsystem: recording, api, ui
tags: [episode, finalize, upload-queue, history, tauri, zustand, s3]

# Dependency graph
requires:
  - phase: 03-06
    provides: recording controls and episode review overlay
  - phase: 03-07
    provides: upload queue infrastructure and upload indicator component
provides:
  - finalize_episode command (API push + offline queue + S3 upload enqueue)
  - delete_episode command (cancel upload, remove files, API discard)
  - list_local_episodes command (in-memory episode tracking)
  - EpisodeHistory component (task-scoped and global views)
  - Episode lifecycle integration in taskStore (acceptEpisode -> finalize -> upload)
affects: [03-09-session-polish, future-upload-resume, future-episode-qc]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "In-memory Vec<EpisodeRecord> in AppState for fast local episode tracking"
    - "Fire-and-forget finalization from sync acceptEpisode action"
    - "Offline-first: API call queued if network unavailable, upload always queued"

key-files:
  created:
    - station/src/components/episode-history.tsx
  modified:
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/state.rs
    - station/src-tauri/src/lib.rs
    - station/src/lib/tauri.ts
    - station/src/stores/taskStore.ts
    - station/src/components/task-recording-view.tsx
    - station/src/App.tsx

key-decisions:
  - "In-memory Vec<EpisodeRecord> for MVP episode tracking (not SQLite table)"
  - "Finalization fire-and-forget from sync acceptEpisode to avoid blocking UI"
  - "EpisodeCreate posted to API on finalize, then update_episode with frame_count/duration_secs"
  - "Delete gated on upload_status: in_progress uploads cannot be deleted"

patterns-established:
  - "Offline-first episode lifecycle: create API record or queue, then always enqueue upload"
  - "Collapsible history panel pattern with count badge for episode lists"

# Metrics
duration: 5min
completed: 2026-02-08
---

# Phase 3 Plan 08: Episode History & Metadata Push Summary

**Episode finalization pipeline with API metadata push (offline-capable), S3 upload auto-queue, and dual-mode episode history UI with delete capability**

## Performance

- **Duration:** 5 min
- **Started:** 2026-02-08T02:05:25Z
- **Completed:** 2026-02-08T02:10:01Z
- **Tasks:** 2
- **Files modified:** 7 (1 created, 6 modified)

## Accomplishments

- finalize_episode command creates API episode record (or queues offline), enqueues S3 upload automatically
- delete_episode command safely cancels pending uploads, deletes local files, marks API as discarded
- EpisodeHistory component supports both task-scoped (in recording view) and global (in home sidebar) modes
- acceptEpisode in taskStore now triggers full finalization pipeline before advancing episode counter

## Task Commits

Each task was committed atomically:

1. **Task 1: Add episode finalization and delete Rust commands** - `d724ebc` (feat)
2. **Task 2: Create episode history component and wire into views** - `b92fe4b` (feat)

## Files Created/Modified

- `station/src/components/episode-history.tsx` - Dual-mode episode history list with delete, upload indicator, collapsible panel
- `station/src-tauri/src/commands.rs` - finalize_episode, delete_episode, list_local_episodes commands
- `station/src-tauri/src/state.rs` - EpisodeRecord struct, episodes Vec in AppState
- `station/src-tauri/src/lib.rs` - Register new commands in generate_handler
- `station/src/lib/tauri.ts` - EpisodeRecord type, finalizeEpisode/deleteEpisode/listLocalEpisodes wrappers
- `station/src/stores/taskStore.ts` - episodes/globalEpisodes state, loadEpisodes/finalizeCurrentEpisode/deleteEpisode actions
- `station/src/components/task-recording-view.tsx` - Added EpisodeHistory in task mode to left sidebar
- `station/src/App.tsx` - Added global EpisodeHistory below task list in home view sidebar

## Decisions Made

- Used in-memory Vec<EpisodeRecord> for episode tracking rather than a SQLite table. For MVP, episodes persist only during app session. A future plan can add SQLite persistence if needed for cross-session history.
- Finalization is fire-and-forget from the sync `acceptEpisode` action. The async `finalizeCurrentEpisode` runs in the background so the UI transitions immediately. Errors are caught and logged but don't block the operator.
- Episode API create + update split: `create_episode` establishes the record, then `update_episode` patches in frame_count and duration_secs (which aren't on EpisodeCreate).
- Delete is gated on upload_status: episodes with in_progress uploads cannot be deleted to avoid partial S3 state.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- Episode lifecycle complete: record -> review -> finalize -> upload
- Ready for 03-09 (session polish) which builds on the full recording + upload pipeline
- Upload progress and episode history provide operator visibility into the complete data flow

## Self-Check: PASSED

---
*Phase: 03-data-collection-workflow*
*Completed: 2026-02-08*
