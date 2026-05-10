---
phase: 04-service-extraction
plan: 04
subsystem: api
tags: [fastapi, service-extraction, cleanup, taskiq, router-deletion]

# Dependency graph
requires:
  - phase: 04-service-extraction
    provides: "17 independently-importable service sub-apps in services/*/, core.features.ensemble_pipeline"
provides:
  - "core/tasks.py with @broker.task decorated process_episode_task and process_batch_task"
  - "api/routers/ DELETED -- all routing now lives in services/*/routes.py"
  - "api/main.py updated to import routers from services/*/routes.py"
  - "Phase 4 complete: all 6 ROADMAP success criteria verified"
affects: [05-gateway-composition]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Taskiq task definitions in core/tasks.py importable from core (not trapped in api.ensemble sub-app)"
    - "api/ensemble/tasks.py re-exports from core.tasks for backward compatibility"
    - "api/main.py router includes now source from services/*/routes.py"

key-files:
  created:
    - teleop-manager/backend/core/tasks.py
  modified:
    - teleop-manager/backend/api/ensemble/tasks.py
    - teleop-manager/backend/api/main.py
    - teleop-manager/backend/core/features/ensemble_pipeline.py
  deleted:
    - teleop-manager/backend/api/routers/ (21 router files + __init__.py)

key-decisions:
  - "core/tasks.py imports broker from api.ensemble.broker (broker instance stays in api.ensemble per ROADMAP decision -- gateway owns lifespan)"
  - "api/ensemble/tasks.py kept as thin re-export from core.tasks for backward compatibility"
  - "api/main.py updated to import from services/*/routes.py rather than left broken (ensures monolith app still functions during transition)"
  - "core/features/ensemble_pipeline.py updated to import tasks from core.tasks (not api.ensemble.tasks)"

patterns-established:
  - "Task definitions importable from core.tasks -- decoupled from sub-app module path"
  - "api/main.py monolith app sources routers from services layer during transition to gateway"

requirements-completed: [SRVC-18, QUAL-02]

# Metrics
duration: 3min
completed: 2026-02-22
---

# Phase 4 Plan 04: Router Cleanup and Final Verification Summary

**Deleted api/routers/ (21 files), created core/tasks.py with taskiq task definitions, and verified all 6 Phase 4 ROADMAP success criteria across 17 independently-importable services**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-22T03:51:11Z
- **Completed:** 2026-02-22T03:54:00Z
- **Tasks:** 1
- **Files modified:** 26

## Accomplishments
- Deleted entire `api/routers/` directory (21 router files + `__init__.py`), removing the last vestige of monolithic routing
- Created `core/tasks.py` with `@broker.task` decorated `process_episode_task` and `process_batch_task` -- task definitions now importable from core
- Updated `api/main.py` to import routers from `services/*/routes.py` instead of deleted `api/routers/*`
- Updated `core/features/ensemble_pipeline.py` to import tasks from `core.tasks` instead of `api.ensemble.tasks`
- Verified all 6 Phase 4 ROADMAP success criteria:
  1. Each of 17 services parseable and structurally correct as independent sub-apps
  2. All 17 services have `GET /health` endpoint returning `{"status": "ok"}`
  3. No route handler has direct `db.execute()` or inline business logic
  4. No cross-service imports (zero violations across all services)
  5. `api/routers/` directory deleted -- all routing in `services/*/routes.py`
  6. Ensemble taskiq task definitions exist in `core/tasks.py` (not in sub-app lifespan)

## Task Commits

Each task was committed atomically:

1. **Task 1: Move taskiq tasks to core and delete api/routers/** - `19579dc` (feat)

## Files Created/Modified
- `teleop-manager/backend/core/tasks.py` - Taskiq task definitions with @broker.task decorators (process_episode_task, process_batch_task)
- `teleop-manager/backend/api/ensemble/tasks.py` - Re-exports from core.tasks for backward compatibility
- `teleop-manager/backend/api/main.py` - Router includes updated from api.routers to services/*/routes.py
- `teleop-manager/backend/core/features/ensemble_pipeline.py` - Task imports updated from api.ensemble.tasks to core.tasks
- `teleop-manager/backend/api/routers/` - DELETED (21 files: auth, users, me, invitations, camera_modules, saved_robot_configs, models, vocabularies, stations, ws, tasks, trials, episodes, sync, uploads, collections, qc, annotations, annotation_assignments, ensemble_runs, dashboard)

## Decisions Made
- `core/tasks.py` imports broker from `api.ensemble.broker` -- the broker instance stays in `api.ensemble` per ROADMAP decision (gateway owns lifespan, broker initialization happens there)
- `api/ensemble/tasks.py` kept as thin re-export module rather than deleted, providing backward compatibility for any existing dispatch calls
- `api/main.py` updated to import from `services/*/routes.py` rather than left broken -- ensures the monolith app still works during transition to gateway (Phase 5)
- `core/features/ensemble_pipeline.py` lazy imports updated from `api.ensemble.tasks` to `core.tasks` to remove the circular dependency through the old router layer

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- Phase 4 (Service Extraction) is complete -- all 17 services extracted as independent FastAPI sub-applications
- Ready for Phase 5 (Gateway Composition): mount all 17 services under a unified gateway with shared middleware
- The `api/main.py` monolith app still works but sources routers from `services/*/routes.py` -- gateway will replace it entirely
- `core/tasks.py` available for gateway lifespan to manage taskiq broker with task definitions in core

## Self-Check: PASSED

All key files verified: core/tasks.py exists, api/routers/ deleted, api/main.py updated, api/ensemble/tasks.py re-exports, core/features/ensemble_pipeline.py updated. Task commit 19579dc verified in git history.

---
*Phase: 04-service-extraction*
*Completed: 2026-02-22*
