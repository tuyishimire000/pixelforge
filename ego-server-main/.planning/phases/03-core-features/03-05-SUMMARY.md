---
phase: 03-core-features
plan: 05
subsystem: api
tags: [async, sqlalchemy, business-logic, feature-modules, lifecycle]

# Dependency graph
requires:
  - phase: 03-02
    provides: station_lifecycle, email, config_audit in core/features/
  - phase: 03-03
    provides: episode_lifecycle, qc_analysis in core/features/
  - phase: 03-04
    provides: dataset_aggregation in core/features/
provides:
  - 9 new core/features/ modules covering all remaining router inline business logic
  - collection_lifecycle (batch create, update with cascade)
  - qc_lifecycle (task summary, collection stats, update, recheck pipeline)
  - task_lifecycle (stats, aggregation trigger, QC distribution)
  - upload_lifecycle (update with QC cascade, retry)
  - sync (batch operation processor)
  - dashboard (overview, activity feed, admin summary -- read-only)
  - ensemble_pipeline (batch trigger, retry)
  - annotation_workflow (distribution, queue, status, reassign, stats, review)
  - annotation_lifecycle (create, version, regenerate narration)
affects: [03-06, 04-router-rewiring, 05-service-layer]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Feature functions accept AsyncSession as first parameter (FEAT-03 pattern)"
    - "Cross-domain cascades via import from sibling core.features.* modules"
    - "Lazy imports for api.ensemble.* (subsystem not yet migrated to core)"
    - "Read-only dashboard module imports only from core.repository (no sibling features)"

key-files:
  created:
    - teleop-manager/backend/core/features/collection_lifecycle.py
    - teleop-manager/backend/core/features/qc_lifecycle.py
    - teleop-manager/backend/core/features/task_lifecycle.py
    - teleop-manager/backend/core/features/upload_lifecycle.py
    - teleop-manager/backend/core/features/sync.py
    - teleop-manager/backend/core/features/dashboard.py
    - teleop-manager/backend/core/features/ensemble_pipeline.py
    - teleop-manager/backend/core/features/annotation_workflow.py
    - teleop-manager/backend/core/features/annotation_lifecycle.py
  modified:
    - teleop-manager/backend/core/features/__init__.py

key-decisions:
  - "ensemble_pipeline.py and annotation_lifecycle.py retain lazy api.ensemble imports (subsystem not yet migrated to core, same pattern as compatibility.py)"
  - "enrich_qc_response is synchronous (no db arg) -- transforms ORM model data without DB access"
  - "dashboard.py is read-only -- imports only from core.repository, no sibling feature imports"
  - "sync.py process_sync_batch accepts operation dicts (not Pydantic models) for framework independence"

patterns-established:
  - "Lifecycle modules raise ValueError/RuntimeError instead of HTTPException -- routers map to HTTP status"
  - "Public functions accept AsyncSession as db parameter; caller owns commit"
  - "Cross-domain imports: task_lifecycle -> dataset_aggregation, qc_lifecycle -> qc_analysis, collection_lifecycle -> episode_lifecycle"

requirements-completed: [FEAT-01, FEAT-02]

# Metrics
duration: 7min
completed: 2026-02-22
---

# Phase 3 Plan 5: Extract Router Inline Logic Summary

**9 feature modules extracted from router inline business logic covering collections, QC, tasks, uploads, sync, dashboard, ensemble, and annotations**

## Performance

- **Duration:** 7 min
- **Started:** 2026-02-22T01:40:37Z
- **Completed:** 2026-02-22T01:48:03Z
- **Tasks:** 2
- **Files modified:** 10

## Accomplishments
- Extracted all remaining inline business logic from 9 router files into core/features/ modules
- Every extracted function accepts AsyncSession as first parameter for framework independence
- Zero top-level api.* imports across all 9 new modules (lazy imports only for unmigrated ensemble subsystem)
- Updated core/features/__init__.py with re-exports for all 9 new modules

## Task Commits

Each task was committed atomically:

1. **Task 1: Extract 7 lifecycle feature modules** - `cbabc95` (feat)
2. **Task 2: Extract annotation modules and update __init__.py** - `d5345cc` (feat)

## Files Created/Modified
- `teleop-manager/backend/core/features/collection_lifecycle.py` - Batch creation, annotation helpers, update with QC cascade
- `teleop-manager/backend/core/features/qc_lifecycle.py` - Task summary, collection stats, result update, recheck pipeline
- `teleop-manager/backend/core/features/task_lifecycle.py` - Task stats, aggregation trigger, QC distribution
- `teleop-manager/backend/core/features/upload_lifecycle.py` - Upload update with QC cascade, retry
- `teleop-manager/backend/core/features/sync.py` - Sync batch operation processor
- `teleop-manager/backend/core/features/dashboard.py` - Overview, activity feed, admin summary (read-only)
- `teleop-manager/backend/core/features/ensemble_pipeline.py` - Batch trigger, retry
- `teleop-manager/backend/core/features/annotation_workflow.py` - Distribution, queue, status, reassign, stats, review
- `teleop-manager/backend/core/features/annotation_lifecycle.py` - Create, version with optimistic locking, regenerate narration
- `teleop-manager/backend/core/features/__init__.py` - Updated with re-exports for all 9 new modules

## Decisions Made
- ensemble_pipeline.py and annotation_lifecycle.py retain lazy api.ensemble imports inside function bodies -- the ensemble adapter subsystem hasn't been migrated to core yet, matching the existing compatibility.py pattern noted in STATE.md decision [03-01]
- enrich_qc_response is a synchronous helper (no AsyncSession) because it only transforms in-memory ORM data without DB access
- dashboard.py is strictly read-only -- imports only from core.repository with no sibling feature imports, following the canonical cross-domain reader pattern from ROADMAP
- sync.py process_sync_batch accepts plain dicts (not Pydantic models) for framework independence -- Pydantic schema parsing stays in the router layer

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- All business logic now exists in core/features/ -- routers still contain inline logic AND the new modules
- Ready for Plan 06 (router rewiring to call core/features/ instead of inline logic)
- 9 new modules provide the complete feature surface needed for service layer construction in Phase 4

## Self-Check: PASSED

- All 10 files verified present on disk
- Commits cbabc95 and d5345cc verified in git log

---
*Phase: 03-core-features*
*Completed: 2026-02-22*
