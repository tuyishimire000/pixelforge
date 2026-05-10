---
phase: "03-data-collection-workflow"
plan: 10
subsystem: "station-tauri"
tags: ["sqlite", "episode-persistence", "offline-queue", "rust"]

requires:
  - "03-04"  # Episode lifecycle commands (finalize_episode, delete_episode, list_local_episodes)
  - "03-06"  # Upload queue SQLite foundation (offline_queue.rs, init_db)

provides:
  - "Episodes table in SQLite (teleop_queue.db)"
  - "Episode CRUD functions (insert, get, delete, update_upload_status)"
  - "SQLite-first episode reads with in-memory fallback"
  - "Startup pre-population of in-memory episode cache"

affects:
  - "03-11"  # Auto-accept flow uses persisted episodes
  - "Future upload status tracking (update_episode_upload_status ready)"

tech-stack:
  added: []
  patterns:
    - "SQLite-primary + in-memory-cache dual-write for episode records"
    - "Async Tauri command for list_local_episodes (was sync)"

key-files:
  created: []
  modified:
    - "station/src-tauri/src/offline_queue.rs"
    - "station/src-tauri/src/commands.rs"
    - "station/src-tauri/src/lib.rs"

key-decisions:
  - decision: "Dual-write pattern: SQLite as primary, in-memory Vec as cache"
    why: "SQLite provides persistence; in-memory cache provides fast reads and backwards compatibility"
  - decision: "list_local_episodes changed from sync to async"
    why: "SQLite reads via tokio_rusqlite require async; frontend invoke() already handles Result types"
  - decision: "Graceful degradation: log warnings on SQLite failures, fall back to in-memory"
    why: "Episode history should never crash the app; partial data is better than a hard error"

duration: "3min"
completed: "2026-02-08"
---

# Phase 03 Plan 10: SQLite Episode Persistence Summary

**Episodes persist to SQLite `teleop_queue.db` with in-memory cache as secondary, surviving app restarts.**

## Performance

- Duration: ~3 minutes
- Compilation: cargo check passes with no new warnings (pre-existing warnings only)
- 2 tasks completed, 2 commits

## Accomplishments

1. **Episodes table DDL** added to `init_db()` alongside existing `upload_queue` and `pending_api_calls` tables -- 9 columns covering id, collection, index, path, duration, frames, status, upload_status, and timestamp.

2. **Four CRUD functions** added to `offline_queue.rs`: `insert_episode`, `get_episodes` (with optional collection_id filter), `delete_episode_record`, and `update_episode_upload_status`.

3. **finalize_episode** now writes to SQLite before pushing to the in-memory cache -- episodes survive app restart.

4. **list_local_episodes** converted from sync to async, reads from SQLite as primary source with in-memory fallback on SQLite failure.

5. **delete_episode** now removes the record from SQLite before cleaning the in-memory cache.

6. **Startup pre-population** in `lib.rs` loads all episodes from SQLite into the in-memory `Vec<EpisodeRecord>` cache immediately after database initialization.

## Task Commits

| Task | Name | Commit | Key Changes |
|------|------|--------|-------------|
| 1 | Add episodes table and CRUD to SQLite | `dacb9cc` | offline_queue.rs: DDL + 4 CRUD functions |
| 2 | Wire SQLite through commands and startup | `08a3a96` | commands.rs: SQLite calls; lib.rs: startup cache |

## Files Modified

| File | Changes |
|------|---------|
| `station/src-tauri/src/offline_queue.rs` | +episodes table DDL, +insert_episode, +get_episodes, +delete_episode_record, +update_episode_upload_status |
| `station/src-tauri/src/commands.rs` | finalize_episode writes SQLite, list_local_episodes async+SQLite, delete_episode removes from SQLite |
| `station/src-tauri/src/lib.rs` | Pre-populate in-memory episode cache from SQLite on startup |

## Decisions Made

1. **Dual-write pattern** (SQLite primary + in-memory cache): Preserves fast reads for existing code paths while adding persistence. Both are kept in sync on write operations.

2. **Async list_local_episodes**: Changed from sync `fn` to `async fn` returning `Result<Vec<EpisodeRecord>, CommandError>`. The Tauri invoke handler already supports async commands and Result return types.

3. **Graceful degradation**: All SQLite operations use `if let Ok(db)` or `match ... Err => log::warn` patterns rather than hard errors, ensuring episode operations never crash the app.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Fixed Rust borrow checker error in get_episodes**

- **Found during:** Task 1
- **Issue:** `stmt` (prepared statement) was dropped at the end of an `if let` branch while `query_map` iterator still held a borrow, causing E0597.
- **Fix:** Collected query results into a local `let rows = ...` variable before the branch ended, following the same pattern Rust suggested and matching other functions in the file.
- **Files modified:** `station/src-tauri/src/offline_queue.rs`
- **Commit:** `dacb9cc`

## Issues Encountered

None beyond the borrow checker issue fixed during Task 1.

## Next Phase Readiness

- **Episode persistence is complete**: Episodes survive app restarts, enabling reliable episode history.
- **`update_episode_upload_status` is ready** for future use when the upload loop needs to reflect upload progress back to episode records.
- **No blockers** for subsequent plans.

## Self-Check: PASSED
