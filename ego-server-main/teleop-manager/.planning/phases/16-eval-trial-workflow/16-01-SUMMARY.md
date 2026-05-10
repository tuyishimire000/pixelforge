---
phase: 16-eval-trial-workflow
plan: 01
subsystem: api, station
tags: [pydantic, serde, tauri, typescript, zustand, eval, trial]

# Dependency graph
requires:
  - phase: 14-model-management
    provides: "Model DB model, ModelResponse types, model_id FK"
  - phase: 15-inference-pipeline
    provides: "Inference node, control mode switching, TaskContext struct"
provides:
  - "API schemas expose eval_criteria, model_id, target_trials, completed_trials"
  - "Rust TaskContext with task_type, model_id, eval_criteria, target_trials, completed_trials"
  - "Rust TrialCreate/TrialUpdate/TrialResponse types"
  - "ApiClient create_trial and update_trial methods"
  - "Tauri create_trial and update_trial commands"
  - "TypeScript TrialResponse interface and createTrial/updateTrial wrappers"
  - "taskStore passes eval fields from API to TaskContext on collection selection"
affects: [16-02 trial state machine, 16-03 trial UI, 16-04 trial summary]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Eval fields flow: API schema -> Rust API model -> Rust TaskContext -> TypeScript TaskContext"
    - "Trial CRUD pattern: ApiClient method -> Tauri command -> TypeScript wrapper"

key-files:
  created: []
  modified:
    - api/schemas/task.py
    - api/schemas/collection.py
    - api/schemas/trial.py
    - station/src-tauri/src/task_context.rs
    - station/src-tauri/src/api_client/models.rs
    - station/src-tauri/src/api_client/client.rs
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs
    - station/src/lib/tauri.ts
    - station/src/stores/taskStore.ts

key-decisions:
  - "TaskContext task_type defaults to data_collection via serde default function"
  - "Trial commands extract station_id from auth state, same pattern as finalize_episode"
  - "ApiClient gets dedicated create_trial/update_trial methods rather than exposing private authed_post/authed_patch"

patterns-established:
  - "Trial CRUD: ApiClient method -> Tauri command -> TypeScript invoke wrapper"
  - "Eval field propagation: API TaskResponse + CollectionResponse -> selectTask params -> Rust TaskContext -> TS TaskContext"

# Metrics
duration: 5min
completed: 2026-02-18
---

# Phase 16 Plan 01: Eval Field Plumbing Summary

**Full-stack eval field plumbing: API schemas, Rust types, Tauri trial CRUD commands, TypeScript interfaces, and taskStore eval wiring**

## Performance

- **Duration:** 5 min
- **Started:** 2026-02-17T23:40:04Z
- **Completed:** 2026-02-17T23:45:10Z
- **Tasks:** 2
- **Files modified:** 10

## Accomplishments
- Extended API schemas to expose eval_criteria, model_id, target_trials, completed_trials (already in DB models but missing from schemas)
- Added TrialCreate/TrialUpdate/TrialResponse Rust types and ApiClient methods for trial CRUD
- Created create_trial and update_trial Tauri commands registered in generate_handler!
- Extended TypeScript interfaces (TaskResponse, CollectionResponse, TaskContext, TrialResponse) with eval fields
- Wired taskStore.selectCollection to propagate eval fields from API into TaskContext

## Task Commits

Each task was committed atomically:

1. **Task 1: Extend API schemas and Rust types with eval fields** - `dc388e9` (feat)
2. **Task 2: Add Tauri commands, TypeScript types, and taskStore eval wiring** - `5978e66` (feat)

## Files Created/Modified
- `api/schemas/task.py` - Added eval_criteria and model_id to TaskCreate/TaskUpdate/TaskResponse
- `api/schemas/collection.py` - Added target_trials and completed_trials to CollectionCreate/CollectionUpdate/CollectionResponse
- `api/schemas/trial.py` - Added episode_id to TrialUpdate for post-finalization linking
- `station/src-tauri/src/task_context.rs` - Added task_type, model_id, eval_criteria, target_trials, completed_trials to TaskContext
- `station/src-tauri/src/api_client/models.rs` - Added eval fields to TaskResponse/CollectionResponse, added TrialCreate/TrialUpdate/TrialResponse
- `station/src-tauri/src/api_client/client.rs` - Added create_trial and update_trial ApiClient methods
- `station/src-tauri/src/commands.rs` - Extended select_task with eval params, added create_trial and update_trial commands
- `station/src-tauri/src/lib.rs` - Registered create_trial and update_trial in generate_handler!
- `station/src/lib/tauri.ts` - Added TrialResponse type, extended interfaces, added createTrial/updateTrial wrappers
- `station/src/stores/taskStore.ts` - Extended selectCollection to pass eval fields to selectTask

## Decisions Made
- TaskContext.task_type uses serde default function to preserve backward compatibility with existing serialized contexts
- Trial commands use dedicated ApiClient methods (create_trial/update_trial) rather than exposing private authed_post/authed_patch helpers directly
- Station_id extraction for trial creation follows the same auth state pattern as finalize_episode

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Added ApiClient methods for trial CRUD**
- **Found during:** Task 2 (Tauri commands)
- **Issue:** Plan specified calling authed_post/authed_patch directly from commands, but these are private ApiClient methods
- **Fix:** Added public create_trial and update_trial methods to ApiClient following the existing pattern (create_episode, update_episode)
- **Files modified:** station/src-tauri/src/api_client/client.rs
- **Verification:** cargo check passes
- **Committed in:** 5978e66 (Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking)
**Impact on plan:** Necessary fix to follow existing codebase patterns. No scope creep.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- TaskContext now carries eval metadata (task_type, model_id, eval_criteria, target_trials, completed_trials)
- Trial CRUD is accessible from TypeScript via Tauri commands
- Ready for Plan 02 (trial state machine) to build on these types and commands

## Self-Check: PASSED

All 10 modified files verified present. Both task commits (dc388e9, 5978e66) verified in git log. SUMMARY.md exists.

---
*Phase: 16-eval-trial-workflow*
*Completed: 2026-02-18*
