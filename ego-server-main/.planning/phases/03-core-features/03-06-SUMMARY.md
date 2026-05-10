---
phase: 03-core-features
plan: 06
subsystem: api
tags: [router-rewiring, import-migration, api-services-deletion, thin-routers]

# Dependency graph
requires:
  - phase: 03-05
    provides: 9 feature modules extracted from router inline logic into core/features/
  - phase: 03-01
    provides: core/features/ package structure, exceptions, core/schemas/ base classes, auth/crypto/compatibility
  - phase: 03-02
    provides: email_service, station_lifecycle in core/features/
  - phase: 03-03
    provides: episode_lifecycle, qc_analysis in core/features/
  - phase: 03-04
    provides: dataset_aggregation in core/features/
provides:
  - All 18 router files rewired to import from core.features.* (not api.services.*)
  - Routers slimmed to thin wrappers (extract params, auth check, call feature, return response)
  - api/services/ directory fully deleted (12 service files removed, 3936 lines deleted net)
  - core/auth_middleware.py imports decode_access_token from core.features.auth
  - worker/main.py imports from core.features.dataset_aggregation
  - Phase 3 fully complete -- all business logic exclusively in core/features/
affects: [04-foundation-services, 05-data-pipeline-services, 06-analytics-services]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Thin router pattern: extract HTTP params -> auth check -> call core.features.* -> return response"
    - "No inline business logic in routers -- all delegated to core/features/"
    - "No direct DB queries in routers (db.execute, select(), .filter() eliminated)"

key-files:
  created: []
  modified:
    - teleop-manager/backend/api/routers/auth.py
    - teleop-manager/backend/api/routers/collections.py
    - teleop-manager/backend/api/routers/episodes.py
    - teleop-manager/backend/api/routers/qc.py
    - teleop-manager/backend/api/routers/tasks.py
    - teleop-manager/backend/api/routers/annotation_assignments.py
    - teleop-manager/backend/api/routers/annotations.py
    - teleop-manager/backend/api/routers/uploads.py
    - teleop-manager/backend/api/routers/sync.py
    - teleop-manager/backend/api/routers/dashboard.py
    - teleop-manager/backend/api/routers/ensemble_runs.py
    - teleop-manager/backend/api/routers/stations.py
    - teleop-manager/backend/api/routers/invitations.py
    - teleop-manager/backend/api/routers/users.py
    - teleop-manager/backend/api/routers/me.py
    - teleop-manager/backend/api/routers/camera_modules.py
    - teleop-manager/backend/api/routers/saved_robot_configs.py
    - teleop-manager/backend/api/routers/vocabularies.py
    - teleop-manager/backend/api/routers/ws.py
    - teleop-manager/backend/core/auth_middleware.py
    - teleop-manager/backend/worker/main.py
    - teleop-manager/backend/api/scripts/backfill_uploads_qc.py
    - teleop-manager/backend/api/scripts/seed_aloha_towel.py
    - teleop-manager/backend/api/scripts/seed_test_data.py
    - teleop-manager/backend/api/tests/conftest.py
    - teleop-manager/backend/api/tests/run_agg_tests.py
    - teleop-manager/backend/api/tests/test_dataset_aggregation.py
  deleted:
    - teleop-manager/backend/api/services/__init__.py
    - teleop-manager/backend/api/services/auth_service.py
    - teleop-manager/backend/api/services/compatibility.py
    - teleop-manager/backend/api/services/config_audit.py
    - teleop-manager/backend/api/services/crypto.py
    - teleop-manager/backend/api/services/dataset_aggregation.py
    - teleop-manager/backend/api/services/email_service.py
    - teleop-manager/backend/api/services/episode_lifecycle.py
    - teleop-manager/backend/api/services/qc_analysis.py
    - teleop-manager/backend/api/services/state_machines.py
    - teleop-manager/backend/api/services/station_service.py
    - teleop-manager/backend/api/services/AGGREGATION_OPTIMIZATION.md

key-decisions:
  - "Deleted api/services/ entirely per CONTEXT.md locked decision -- no re-exports, no thin wrappers"
  - "core/auth_middleware.py decode_access_token imported from core.features.auth (replaced inlined copy from Phase 1)"
  - "api/services/__pycache__/ left as bytecode artifact -- not source code, no cleanup needed"

patterns-established:
  - "Thin router pattern validated across all 18 routers -- no inline business logic"
  - "All core.features.* imports resolved from routers, middleware, worker, scripts, and tests"

requirements-completed: [FEAT-01, FEAT-02, FEAT-03, QUAL-03]

# Metrics
duration: 12min
completed: 2026-02-22
---

# Phase 3 Plan 6: Router Rewiring, Slim Routers, and api/services/ Deletion Summary

**All 18 routers rewired to core.features.*, inline business logic replaced with thin wrapper calls, api/services/ directory deleted (12 files, 3936 net lines removed)**

## Performance

- **Duration:** 12 min (across checkpoint continuation)
- **Started:** 2026-02-22T01:50:00Z
- **Completed:** 2026-02-22T02:08:00Z
- **Tasks:** 4 (3 auto + 1 checkpoint:verify)
- **Files modified:** 37 (27 modified, 12 deleted)

## Accomplishments
- Rewired all 18 router files from `api.services.*` to `core.features.*` imports (Task 1)
- Slimmed 11 routers by replacing inline business logic with `core.features.*` calls -- each endpoint now follows thin wrapper pattern (Task 2)
- Updated all remaining import sites (auth_middleware, worker/main.py, scripts, tests) and deleted the entire `api/services/` directory (Task 3)
- Verified Phase 3 success criteria: zero `from api.services` imports, zero direct DB queries in routers, all ROADMAP-required function names resolve, no circular imports (Task 4)

## Task Commits

Each task was committed atomically:

1. **Task 1: Mechanical import-path updates across all routers** - `2d5b910` (refactor)
2. **Task 2: Slim routers by replacing inline business logic with core/features/ calls** - `e91cdf0` (refactor)
3. **Task 3: Update remaining import sites and delete api/services/** - `0d1fedf` (feat)
4. **Task 4: Final phase verification** - checkpoint:verify (approved, no commit needed)

## Files Created/Modified

**Routers rewired (18 files):**
- `teleop-manager/backend/api/routers/auth.py` - Thin auth router delegating to core.features.auth
- `teleop-manager/backend/api/routers/collections.py` - Delegated batch_create, annotation helpers to core.features.collection_lifecycle
- `teleop-manager/backend/api/routers/episodes.py` - Delegated to core.features.episode_lifecycle
- `teleop-manager/backend/api/routers/qc.py` - Delegated task summary, stats, recheck to core.features.qc_lifecycle
- `teleop-manager/backend/api/routers/tasks.py` - Delegated stats, aggregation, QC distribution to core.features.task_lifecycle
- `teleop-manager/backend/api/routers/annotation_assignments.py` - Delegated to core.features.annotation_workflow
- `teleop-manager/backend/api/routers/annotations.py` - Delegated to core.features.annotation_lifecycle
- `teleop-manager/backend/api/routers/uploads.py` - Delegated to core.features.upload_lifecycle
- `teleop-manager/backend/api/routers/sync.py` - Delegated to core.features.sync
- `teleop-manager/backend/api/routers/dashboard.py` - Delegated to core.features.dashboard
- `teleop-manager/backend/api/routers/ensemble_runs.py` - Delegated to core.features.ensemble_pipeline
- `teleop-manager/backend/api/routers/stations.py` - Already thin, imports updated
- `teleop-manager/backend/api/routers/invitations.py` - Imports updated
- `teleop-manager/backend/api/routers/users.py` - Imports updated
- `teleop-manager/backend/api/routers/me.py` - Imports updated
- `teleop-manager/backend/api/routers/camera_modules.py` - Imports updated
- `teleop-manager/backend/api/routers/saved_robot_configs.py` - Imports updated
- `teleop-manager/backend/api/routers/vocabularies.py` - Imports updated

**Other import sites updated:**
- `teleop-manager/backend/core/auth_middleware.py` - decode_access_token from core.features.auth
- `teleop-manager/backend/worker/main.py` - dataset_aggregation from core.features
- `teleop-manager/backend/api/scripts/*.py` - 3 seed/backfill scripts updated
- `teleop-manager/backend/api/tests/*.py` - 3 test files updated

**Deleted (12 files):**
- `teleop-manager/backend/api/services/` - Entire directory removed (auth_service, compatibility, config_audit, crypto, dataset_aggregation, email_service, episode_lifecycle, qc_analysis, state_machines, station_service, AGGREGATION_OPTIMIZATION.md, __init__.py)

## Decisions Made
- Deleted api/services/ entirely per CONTEXT.md locked decision -- no re-exports, no thin wrappers. Clean break.
- core/auth_middleware.py now imports decode_access_token from core.features.auth, replacing the inlined copy that was created in Phase 1 to avoid circular api.services imports.
- Left api/services/__pycache__/ as a bytecode artifact -- not source code, harmless, auto-removed on next clean build.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Phase 3 is now fully complete -- all business logic lives exclusively in core/features/
- All 18 routers are thin wrappers ready for extraction into independent service sub-applications in Phase 4
- The thin router pattern is validated and established for all future service work
- No remaining api.services.* imports anywhere in the codebase
- Ready for Phase 4: Foundation Services (auth, users, invitations, hardware, vocabularies)

## Self-Check: PASSED

- Commit 2d5b910 (Task 1): FOUND
- Commit e91cdf0 (Task 2): FOUND
- Commit 0d1fedf (Task 3): FOUND
- File 03-06-SUMMARY.md: FOUND

---
*Phase: 03-core-features*
*Completed: 2026-02-22*
