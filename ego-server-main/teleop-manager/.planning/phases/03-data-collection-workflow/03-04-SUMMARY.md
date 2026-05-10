---
phase: 03-data-collection-workflow
plan: 04
subsystem: ui
tags: [zustand, tauri-commands, task-queue, progress-bar, shadcn]

# Dependency graph
requires:
  - phase: 03-02
    provides: "Rust API client with get_my_collections and get_task endpoints"
provides:
  - "Zustand taskStore for fetching/selecting collections"
  - "TaskList and TaskCard UI components with priority grouping"
  - "Rust select_task command with readiness gate (connection + lease)"
  - "SetTaskContext IPC message type for downstream dataflow"
  - "TaskContext struct persisted in AppState"
affects: [03-05, 03-06, 03-07]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "TaskContext Mutex in AppState for cross-command state"
    - "Hard readiness gate pattern (connection + lease check before task select)"
    - "Priority-grouped task list with threshold (>= 2 = high)"

key-files:
  created:
    - "station/src-tauri/src/task_context.rs"
    - "station/src/stores/taskStore.ts"
    - "station/src/components/task-list.tsx"
    - "station/src/components/task-card.tsx"
    - "station/src/components/ui/skeleton.tsx"
    - "station/src/components/ui/progress.tsx"
  modified:
    - "station/src-tauri/src/commands.rs"
    - "station/src-tauri/src/ipc_protocol.rs"
    - "station/src-tauri/src/state.rs"
    - "station/src-tauri/src/lib.rs"
    - "station/src-tauri/src/api_client/models.rs"
    - "station/src/lib/tauri.ts"

key-decisions:
  - "Empty cameras array on selectTask -- cameras selected later from Dora available_cameras, not from task metadata"
  - "Priority threshold >= 2 for High Priority grouping"
  - "Added Serialize derive to CollectionResponse/TaskResponse to enable Tauri command returns"

patterns-established:
  - "Task queue fetch -> cache -> select pattern with readiness gate"
  - "Priority grouping with threshold-based sections"

# Metrics
duration: 4min
completed: 2026-02-08
---

# Phase 3 Plan 4: Task Queue UI Summary

**Zustand taskStore with fetch/select/clear actions, task list grouped by priority, task cards with progress bars, and Rust commands with readiness gate**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-08T01:46:22Z
- **Completed:** 2026-02-08T01:51:06Z
- **Tasks:** 2
- **Files modified:** 12

## Accomplishments
- Five new Tauri commands: fetch_collections, get_task_details, select_task (with hard readiness gate), clear_task_context, get_task_context
- TaskContext struct stored in AppState Mutex, SetTaskContext IPC message type added
- Zustand taskStore with fetchCollections, selectCollection, clearSelection, refreshCollections actions
- Task list UI with priority grouping (High Priority / Normal), loading skeletons, and empty state
- Task cards showing name, priority badge, progress bar, and episode count with selected highlight

## Task Commits

Each task was committed atomically:

1. **Task 1: Add Rust commands for task queue and IPC set_task_context** - `491ab6c` (feat)
2. **Task 2: Create frontend taskStore and task list UI** - `a4eb120` (feat)

## Files Created/Modified
- `station/src-tauri/src/task_context.rs` - TaskContext struct for active task state
- `station/src-tauri/src/commands.rs` - Five new Tauri commands for task queue
- `station/src-tauri/src/ipc_protocol.rs` - SetTaskContext variant and constructor
- `station/src-tauri/src/state.rs` - task_context Mutex field in AppState
- `station/src-tauri/src/lib.rs` - mod task_context + command registration
- `station/src-tauri/src/api_client/models.rs` - Added Serialize to CollectionResponse, TaskResponse
- `station/src/lib/tauri.ts` - Types and command wrappers for task queue
- `station/src/stores/taskStore.ts` - Zustand store for task queue state
- `station/src/components/task-list.tsx` - Task list view with priority grouping
- `station/src/components/task-card.tsx` - Individual task card component
- `station/src/components/ui/skeleton.tsx` - shadcn Skeleton component
- `station/src/components/ui/progress.tsx` - shadcn Progress component

## Decisions Made
- Empty cameras array passed to selectTask on collection selection -- cameras are not available in task metadata, will be selected from Dora available_cameras in a later plan
- Priority threshold >= 2 for "High Priority" grouping (1 and below = "Normal")
- Added Serialize derive to CollectionResponse and TaskResponse models since Tauri commands need to serialize return values to the frontend

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Added Serialize derive to CollectionResponse and TaskResponse**
- **Found during:** Task 1 (Rust commands)
- **Issue:** fetch_collections and get_task_details commands return these types to the frontend, but they only derived Deserialize
- **Fix:** Added Serialize to both derive macros
- **Files modified:** station/src-tauri/src/api_client/models.rs
- **Verification:** cargo check passes
- **Committed in:** 491ab6c (Task 1 commit)

**2. [Rule 1 - Bug] Removed non-existent default_cameras field reference**
- **Found during:** Task 2 (taskStore)
- **Issue:** Plan referenced taskDetail.default_cameras but TaskResponse has no such field (API doesn't expose it)
- **Fix:** Used empty cameras array with comment noting cameras are selected later from Dora status
- **Files modified:** station/src/stores/taskStore.ts
- **Verification:** TypeScript compiles without errors
- **Committed in:** a4eb120 (Task 2 commit)

---

**Total deviations:** 2 auto-fixed (1 blocking, 1 bug)
**Impact on plan:** Both fixes necessary for compilation. No scope creep.

## Issues Encountered
- Pre-existing TypeScript errors in other components (auth-gate, lease-banner, etc.) prevent `npm run build` from passing, but all new files compile cleanly. The errors are from custom Badge/Alert variant types that were updated by shadcn regeneration in a prior session.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- Task queue UI ready for integration into the main app layout (plan 03-05 or later)
- Recording flow can now use TaskContext for episode tagging
- Camera selection needs to be wired to available_cameras from Dora status

## Self-Check: PASSED

---
*Phase: 03-data-collection-workflow*
*Completed: 2026-02-08*
