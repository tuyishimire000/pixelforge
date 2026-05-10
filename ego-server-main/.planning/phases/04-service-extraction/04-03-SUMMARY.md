---
phase: 04-service-extraction
plan: 03
subsystem: api
tags: [fastapi, service-extraction, sub-application, collections, qc, annotations, assignments, ensemble, dashboard]

# Dependency graph
requires:
  - phase: 04-service-extraction
    provides: "core/exception_handlers.py register_domain_handlers factory, core/rate_limit.py shared limiters, service scaffold pattern from 04-01"
provides:
  - "services/collections/ -- standalone collections sub-application with non-standard mixed route paths"
  - "services/qc/ -- standalone QC sub-application with S3 presigning from core.config"
  - "services/annotations/ -- standalone annotations sub-application with state machine validation"
  - "services/assignments/ -- standalone assignments sub-application with inline enrichment"
  - "services/ensemble/ -- standalone ensemble sub-application with lazy api.ensemble adapter import"
  - "services/dashboard/ -- standalone dashboard sub-application (pure core.features delegation)"
affects: [04-04, 05-gateway-composition]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Collections service uses mixed route paths (/collections, /my/collections) with no router prefix -- gateway mounts at /api/v1"
    - "QC service imports S3 config (MINIO_BUCKET, get_s3_config, get_s3_presign_config) from core.config instead of api.config"
    - "Ensemble service retains lazy import of api.ensemble.adapters.registry inside function body (subsystem not yet migrated)"
    - "Dashboard service is pure delegation to core.features.dashboard with zero api.* imports"
    - "QC and annotations empty path routes changed to '/' per 04-01 pattern"

key-files:
  created:
    - teleop-manager/backend/services/collections/app.py
    - teleop-manager/backend/services/collections/routes.py
    - teleop-manager/backend/services/qc/app.py
    - teleop-manager/backend/services/qc/routes.py
    - teleop-manager/backend/services/annotations/app.py
    - teleop-manager/backend/services/annotations/routes.py
    - teleop-manager/backend/services/assignments/app.py
    - teleop-manager/backend/services/assignments/routes.py
    - teleop-manager/backend/services/ensemble/app.py
    - teleop-manager/backend/services/ensemble/routes.py
    - teleop-manager/backend/services/dashboard/app.py
    - teleop-manager/backend/services/dashboard/routes.py
  modified: []

key-decisions:
  - "QC and annotations empty path routes ('') changed to '/' to match 04-01 pattern avoiding FastAPI validation error"
  - "Assignments list_assignments inline enrichment kept in routes (HTTP-layer response shaping, not business logic)"
  - "Ensemble lazy import of api.ensemble.adapters.registry kept inside function body per Phase 3 pattern"
  - "Dashboard has zero api.schemas imports -- pure core.features delegation"

patterns-established:
  - "Non-standard prefix services (collections) use mixed route paths with no APIRouter prefix"
  - "S3 presigning stays in routes as HTTP-layer concern (not moved to core.features)"
  - "Inline response enrichment (N+1 pattern in assignments) stays in routes when it's response-shaping"

requirements-completed: [SRVC-07, SRVC-12, SRVC-13, SRVC-14, SRVC-16, SRVC-17, SRVC-18, QUAL-02]

# Metrics
duration: 6min
completed: 2026-02-22
---

# Phase 4 Plan 03: Analytics/Intelligence Services Summary

**6 analytics/intelligence FastAPI sub-apps (collections, qc, annotations, assignments, ensemble, dashboard) extracted with S3 config rewiring and lazy ensemble adapter import preserved**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-22T03:40:58Z
- **Completed:** 2026-02-22T03:46:55Z
- **Tasks:** 2
- **Files modified:** 18

## Accomplishments
- Extracted 6 analytics/intelligence services as independently-importable FastAPI sub-applications under `services/`
- Collections service handles non-standard prefix with mixed route paths (`/collections`, `/my/collections`, `/collections/{id}/operators`)
- QC service imports S3 helpers from `core.config` (not `api.config`) for MinIO presigning
- Ensemble service preserves lazy `api.ensemble.adapters.registry` import inside function body
- Dashboard service is pure delegation to `core.features.dashboard` with zero `api.*` imports
- Zero cross-service imports verified across all 17 services in the `services/` directory

## Task Commits

Each task was committed atomically:

1. **Task 1: Extract collections, qc, and annotations services** - `a39fd9c` (feat)
2. **Task 2: Extract assignments, ensemble, and dashboard services** - `c802871` (feat)

## Files Created/Modified
- `teleop-manager/backend/services/collections/{__init__,app,routes}.py` - Collections service: collection CRUD, batch creation, operator assignments with mixed paths
- `teleop-manager/backend/services/qc/{__init__,app,routes}.py` - QC service: QC results CRUD, S3 presigned video URLs, collection stats, recheck
- `teleop-manager/backend/services/annotations/{__init__,app,routes}.py` - Annotations service: immutable versioning, optimistic locking, state machine transitions
- `teleop-manager/backend/services/assignments/{__init__,app,routes}.py` - Assignments service: round-robin distribution, annotator queue, manager review, inline enrichment
- `teleop-manager/backend/services/ensemble/{__init__,app,routes}.py` - Ensemble service: batch triggers, cost reporting, status dashboard, lazy adapter import
- `teleop-manager/backend/services/dashboard/{__init__,app,routes}.py` - Dashboard service: overview, activity feed, admin summary (pure delegation)

## Decisions Made
- QC and annotations empty path routes (`""`) changed to `"/"` to match 04-01 pattern (avoids FastAPI `Prefix and path cannot be both empty` error)
- Assignments `list_assignments` inline enrichment (episode_index, task_name, annotator_name) kept in routes as HTTP-layer response shaping
- Ensemble lazy import of `api.ensemble.adapters.registry` kept inside function body per Phase 3 pattern (subsystem not yet migrated to core)
- Dashboard has no `api.schemas` imports at all -- only uses `core.features.dashboard` functions that return plain dicts

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Changed empty path routes to "/" for QC and annotations**
- **Found during:** Task 1 (service creation)
- **Issue:** QC `@router.post("")` and annotations `@router.post("")` would trigger FastAPI validation error when APIRouter has no prefix
- **Fix:** Changed empty paths to `"/"` per 04-01 established pattern
- **Files modified:** services/qc/routes.py, services/annotations/routes.py
- **Verification:** Both services import without error
- **Committed in:** a39fd9c (Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 bug)
**Impact on plan:** Minor path syntax fix for FastAPI compatibility, same pattern established in 04-01. No scope creep.

## Issues Encountered
None beyond the auto-fixed empty path issue.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- All 17 services now exist under `services/` as independently-importable FastAPI sub-applications
- Ready for 04-04: Gateway composition and router cleanup
- Ensemble service requires `api/ensemble/` module to remain on PYTHONPATH for lazy adapter import

## Self-Check: PASSED

All 18 created files verified present. Both task commits (a39fd9c, c802871) verified in git history.

---
*Phase: 04-service-extraction*
*Completed: 2026-02-22*
