---
phase: 02-repository-layer
plan: 03
subsystem: api, database
tags: [sqlalchemy, repository-pattern, async, fastapi, qc, episodes, sync, aggregation]

# Dependency graph
requires:
  - phase: 02-01
    provides: BaseRepository + 25 model-specific repository classes with custom query methods
provides:
  - "Zero inline db.execute calls in all 10 data domain files (8 routers + 2 services)"
  - "Complex aggregation queries (task stats, QC review queue, z-scores, dataset aggregation) encapsulated as repository methods"
  - "Savepoint-safe repository usage pattern (sync.py begin_nested with repo calls inside)"
  - "QcAssignmentRepo.delete_by_qc_result_id for cascade discard operations"
affects: [02-04, api-routers, episode-lifecycle, dataset-aggregation]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Repository method returns raw tuples for multi-join queries (list_with_context_for_user, list_queue_with_context)"
    - "Savepoint-safe pattern: repo calls inside db.begin_nested() blocks, repos flush-only"
    - "Service functions delegate DB queries to repos, keep domain logic (z-score math, analysis orchestration) local"

key-files:
  created: []
  modified:
    - "backend/api/routers/tasks.py"
    - "backend/api/routers/collections.py"
    - "backend/api/routers/models.py"
    - "backend/api/routers/episodes.py"
    - "backend/api/routers/trials.py"
    - "backend/api/routers/uploads.py"
    - "backend/api/routers/sync.py"
    - "backend/api/routers/qc.py"
    - "backend/api/services/episode_lifecycle.py"
    - "backend/api/services/dataset_aggregation.py"
    - "backend/core/repository/task.py"
    - "backend/core/repository/collection.py"
    - "backend/core/repository/upload.py"
    - "backend/core/repository/qc_assignment.py"
    - "backend/core/repository/config_change.py"
    - "backend/core/repository/task_dataset.py"

key-decisions:
  - "Complex multi-join aggregation queries (TaskRepo.get_stats, QcResultRepo.list_queue_with_context) kept as single repo methods to preserve single-query performance"
  - "Savepoint pattern preserved in sync.py -- repo calls happen inside db.begin_nested() blocks, repos never commit"
  - "episode_lifecycle.py _get_collection_zscore_stats delegates to QcResultRepo.get_jerk_action_stats, keeping numpy z-score math in service layer"
  - "dataset_aggregation.py _build_episode_mappings replaced with EpisodeRepo.list_completed_with_uploads accepting qc_filter parameter"

patterns-established:
  - "Service layer uses repos for all DB access, keeps domain logic (z-score computation, QC analysis, aggregation orchestration) local"
  - "Multi-entity repo methods return raw result tuples for router/service destructuring"
  - "Cascade operations (cascade_episode_discard) use purpose-built repo methods (delete_by_qc_result_id) instead of inline delete statements"

requirements-completed: [REPO-03]

# Metrics
duration: 5min
completed: 2026-02-21
---

# Phase 02 Plan 03: Migrate Data Domain Summary

**Migrated ~130 inline db.execute calls across 10 data domain files (tasks, collections, episodes, QC, sync, lifecycle, aggregation) to repository pattern with zero remaining inline queries**

## Performance

- **Duration:** 5 min
- **Started:** 2026-02-21T23:21:47Z
- **Completed:** 2026-02-21T23:27:39Z
- **Tasks:** 2
- **Files modified:** 16

## Accomplishments
- Eliminated all ~130 inline db.execute calls from the 10 heaviest data domain files
- Migrated complex aggregation queries (task stats 90+ line multi-join, QC review queue with dynamic filters, z-score computations) into single repository methods
- Preserved savepoint pattern in sync.py for per-operation isolation with repo calls inside begin_nested blocks
- Added purpose-built repository methods: QcAssignmentRepo.delete_by_qc_result_id, EpisodeRepo.list_completed_with_uploads, QcResultRepo.list_queue_with_context, QcResultRepo.get_task_summary, and more

## Task Commits

Each task was committed atomically:

1. **Task 1: Migrate tasks.py, collections.py, models.py** - `e41528c` (feat)
2. **Task 2: Migrate episodes.py, trials.py, uploads.py, sync.py, qc.py, episode_lifecycle.py, dataset_aggregation.py** - `4e49ad1` (feat)

## Files Created/Modified

### Routers (0 db.execute remaining in each)
- `backend/api/routers/tasks.py` - Task CRUD, stats, task_datasets, QC distribution (was 35 calls)
- `backend/api/routers/collections.py` - Collection CRUD, operators, episode counts (was 17 calls)
- `backend/api/routers/models.py` - Model CRUD, VRAM-filtered listing (was 6 calls)
- `backend/api/routers/episodes.py` - Episode CRUD, collection lookups (was 7 calls)
- `backend/api/routers/trials.py` - Trial CRUD, eval criteria (was 4 calls)
- `backend/api/routers/uploads.py` - Upload CRUD, presign URLs (was 9 calls)
- `backend/api/routers/sync.py` - Batch sync with savepoints (was 4 calls)
- `backend/api/routers/qc.py` - QC review queue, assignments, stats (was 14 calls)

### Services (0 db.execute remaining in each)
- `backend/api/services/episode_lifecycle.py` - QC auto-creation, z-score flagging, cascade discard (was 9 calls)
- `backend/api/services/dataset_aggregation.py` - LeRobot dataset merging (was 3 calls)

### Repositories (methods added/expanded)
- `backend/core/repository/task.py` - get_stats, get_eval_criteria_for_collection
- `backend/core/repository/collection.py` - list_active, get_sentinel, get_sentinel_id, get_completed_episode_counts, count_all_episodes, CollectionOperatorRepo methods
- `backend/core/repository/upload.py` - QcResultRepo: get_task_summary, list_queue_with_context, get_jerk_action_stats, list_with_episodes_for_collection, get_with_episode, exists_for_episode; DatasetUploadRepo: get_verified_for_episode, get_summary_counts
- `backend/core/repository/qc_assignment.py` - list_with_context_for_user, delete_by_qc_result_id, get_reviewer_stats
- `backend/core/repository/config_change.py` - list_by_entity
- `backend/core/repository/task_dataset.py` - get_latest_by_task, get_building_by_task, list_by_status

## Decisions Made
- Complex multi-join aggregation queries kept as single repo methods to preserve single-query performance (no decomposition into multiple round-trips)
- Savepoint pattern in sync.py preserved -- repos called inside db.begin_nested() blocks, repos flush-only
- episode_lifecycle z-score stats delegated to QcResultRepo.get_jerk_action_stats; numpy math stays in service
- dataset_aggregation episode mapping query delegated to EpisodeRepo.list_completed_with_uploads with qc_filter param

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing Critical] Added QcAssignmentRepo.delete_by_qc_result_id**
- **Found during:** Task 2 (episode_lifecycle.py migration)
- **Issue:** cascade_episode_discard used inline `sa_delete(QcAssignment).where(qc_result_id=...)` -- no repo method existed
- **Fix:** Added `delete_by_qc_result_id` classmethod to QcAssignmentRepo
- **Files modified:** backend/core/repository/qc_assignment.py
- **Verification:** episode_lifecycle.py has zero db.execute calls
- **Committed in:** 4e49ad1 (Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 missing critical functionality)
**Impact on plan:** Necessary repo method for correctness. No scope creep.

## Issues Encountered
None - all migrations followed the repository pattern established in plan 02-01.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- All data domain routers and services now use repository pattern exclusively
- Plan 02-04 can proceed to migrate remaining files (if any) or finalize the repository layer
- All repository methods are tested implicitly through router-level usage

## Self-Check: PASSED

- All 16 modified files exist on disk
- Both task commits (e41528c, 4e49ad1) exist in git history
- All 10 target files have zero db.execute calls confirmed by grep

---
*Phase: 02-repository-layer*
*Completed: 2026-02-21*
