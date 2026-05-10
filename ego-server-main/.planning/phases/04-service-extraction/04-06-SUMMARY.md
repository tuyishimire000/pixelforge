---
phase: 04-service-extraction
plan: 06
subsystem: api
tags: [repository-pattern, setattr-elimination, mutation-delegation, ensemble-pipeline]

# Dependency graph
requires:
  - phase: 02-repository-layer
    provides: BaseRepository.update() with flush+refresh semantics
  - phase: 04-service-extraction
    provides: 17 services extracted with routes.py files
provides:
  - Zero inline ORM setattr mutations in stations, tasks, vocabularies, episodes services
  - All PATCH/update/archive handlers delegate to XRepo.update()
  - core/tasks.py imports run_ensemble_pipeline from core.features.ensemble_pipeline
affects: [05-gateway, 06-finalization]

# Tech tracking
tech-stack:
  added: []
  patterns: [repo-delegation-with-side-effects, re-export-for-layer-boundary]

key-files:
  created: []
  modified:
    - teleop-manager/backend/services/stations/routes.py
    - teleop-manager/backend/services/tasks/routes.py
    - teleop-manager/backend/services/vocabularies/routes.py
    - teleop-manager/backend/services/episodes/routes.py
    - teleop-manager/backend/core/tasks.py
    - teleop-manager/backend/core/features/ensemble_pipeline.py

key-decisions:
  - "Re-export run_ensemble_pipeline from core.features.ensemble_pipeline rather than moving function body -- keeps api.ensemble adapter dependencies isolated"
  - "Vocabularies version bump included in kwargs dict passed to VocabularyRepo.update rather than separate setattr"

patterns-established:
  - "Repo delegation with side effects: fetch old state, call XRepo.update(), then run side effects on the returned updated object"
  - "Re-export pattern for layer boundaries: core.features re-exports from api.ensemble to keep import paths within layer"

requirements-completed: [SRVC-04, SRVC-06, SRVC-09, SRVC-10, SRVC-11, SRVC-12, SRVC-13, SRVC-14, SRVC-15, SRVC-16, SRVC-17, SRVC-03, QUAL-02, SRVC-18]

# Metrics
duration: 3min
completed: 2026-02-22
---

# Phase 4 Plan 6: Inline Mutation Delegation and Core Tasks Import Fix Summary

**Eliminated inline setattr+commit patterns from 4 complex services (stations, tasks, vocabularies, episodes) by delegating to XRepo.update(), and fixed core/tasks.py to import run_ensemble_pipeline from core.features.ensemble_pipeline**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-22T04:19:28Z
- **Completed:** 2026-02-22T04:22:22Z
- **Tasks:** 2
- **Files modified:** 6

## Accomplishments
- Replaced all inline setattr+commit mutation patterns in 4 services with XRepo.update() delegation
- Preserved side effects correctly: config change logging (stations, tasks), version bumps (vocabularies), status transitions (episodes), completion timestamps (task datasets)
- Fixed core/tasks.py to import run_ensemble_pipeline from core.features.ensemble_pipeline via re-export
- Closed Gap 1 (inline mutation) and Gap 2 (import path) from VERIFICATION.md

## Task Commits

Each task was committed atomically:

1. **Task 1: Delegate mutations in stations, tasks, vocabularies, and episodes to repo.update()** - `5924fab` (feat)
2. **Task 2: Fix core/tasks.py to import from core.features.ensemble_pipeline** - `bef28c4` (feat)

## Files Created/Modified
- `teleop-manager/backend/services/stations/routes.py` - update_station delegates to StationRepo.update with config audit preserved
- `teleop-manager/backend/services/tasks/routes.py` - archive/restore/update/aggregation-job delegate to TaskRepo/TaskDatasetRepo.update
- `teleop-manager/backend/services/vocabularies/routes.py` - update/archive delegate to VocabularyRepo.update with version bump in kwargs
- `teleop-manager/backend/services/episodes/routes.py` - update_episode delegates to EpisodeRepo.update with status transitions preserved
- `teleop-manager/backend/core/tasks.py` - process_episode_task imports from core.features.ensemble_pipeline
- `teleop-manager/backend/core/features/ensemble_pipeline.py` - re-exports run_ensemble_pipeline from api.ensemble.pipeline

## Decisions Made
- Re-export run_ensemble_pipeline from core.features.ensemble_pipeline rather than moving the function body -- the function depends heavily on api.ensemble.adapters which is implementation detail
- Vocabularies version bump included in the kwargs dict passed to VocabularyRepo.update rather than done as a separate setattr, keeping the pattern consistent
- Episodes update_episode: removed explicit db.flush() call since BaseRepo.update already does flush+refresh, ensuring status-dependent side effects see the new state

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- No Python venv available for runtime import verification -- verified correctness via static analysis (AST parse, grep for setattr/Repo.update patterns)

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Combined with Plan 04-05, all 9 flagged services now have zero inline ORM setattr mutations
- Gap 1 and Gap 2 from VERIFICATION.md are now closed
- Phase 4 gap closure plans complete, ready for Phase 5 gateway layer

## Self-Check: PASSED

All 6 modified files exist on disk. Both task commits (5924fab, bef28c4) verified in git log.

---
*Phase: 04-service-extraction*
*Completed: 2026-02-22*
