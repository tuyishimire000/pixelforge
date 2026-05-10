---
phase: 04-service-extraction
plan: 02
subsystem: api
tags: [fastapi, service-extraction, sub-application, s3-presigning, station-auth, websocket, sync]

# Dependency graph
requires:
  - phase: 04-service-extraction
    provides: "core/rate_limit.py, core/exception_handlers.py, services/__init__.py, 5 foundation services"
provides:
  - "services/stations/ -- standalone stations sub-application with CRUD, TOFU, heartbeat, events, key rotation, WebSocket"
  - "services/tasks/ -- standalone tasks sub-application with CRUD, dataset aggregation, QC distribution, reviewer management"
  - "services/trials/ -- standalone trials sub-application with CRUD and eval criteria auto-derivation"
  - "services/episodes/ -- standalone episodes sub-application with CRUD, state machine, S3 presigning"
  - "services/sync/ -- standalone sync sub-application with batch push, inline schemas, station auth"
  - "services/uploads/ -- standalone uploads sub-application with CRUD, state machine, S3 presigning, file listing"
affects: [04-03, 04-04, 05-gateway-composition]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "S3 config import from core.config (MINIO_BUCKET, get_s3_config, get_s3_presign_config) -- not api.config"
    - "Station auth from core.station_auth (verify_station_signature, require_approved_station)"
    - "Inline Pydantic schemas kept in routes.py when service-local (sync service pattern)"
    - "WebSocket endpoint included in stations service with core.database.async_session_factory"

key-files:
  created:
    - teleop-manager/backend/services/stations/app.py
    - teleop-manager/backend/services/stations/routes.py
    - teleop-manager/backend/services/tasks/app.py
    - teleop-manager/backend/services/tasks/routes.py
    - teleop-manager/backend/services/trials/app.py
    - teleop-manager/backend/services/trials/routes.py
    - teleop-manager/backend/services/episodes/app.py
    - teleop-manager/backend/services/episodes/routes.py
    - teleop-manager/backend/services/sync/app.py
    - teleop-manager/backend/services/sync/routes.py
    - teleop-manager/backend/services/uploads/app.py
    - teleop-manager/backend/services/uploads/routes.py
  modified: []

key-decisions:
  - "Episodes and uploads S3 config imports use core.config not api.config -- verified both modules export MINIO_BUCKET, get_s3_config, get_s3_presign_config"
  - "Sync inline schemas (SyncOperation, SyncPushRequest, SyncOperationError, SyncPushResponse) kept in services/sync/routes.py as they are service-local"
  - "WebSocket endpoint included in stations service at /ws path (gateway will mount at /api/v1/ws or similar)"
  - "Empty path routes use '/' per Plan 01 convention to avoid FastAPI validation error"

patterns-established:
  - "S3 presigning stays in routes.py (HTTP-layer concern) while business logic delegates to core.features"
  - "Station signature auth from core.station_auth for both station and sync services"
  - "Service-local inline schemas stay in routes.py (not moved to api/schemas/)"

requirements-completed: [SRVC-04, SRVC-06, SRVC-08, SRVC-09, SRVC-10, SRVC-11, SRVC-18, QUAL-02]

# Metrics
duration: 7min
completed: 2026-02-22
---

# Phase 4 Plan 02: Data Pipeline Services Summary

**6 data pipeline FastAPI sub-apps (stations, tasks, trials, episodes, sync, uploads) with S3 presigning from core.config and station auth from core.station_auth**

## Performance

- **Duration:** 7 min
- **Started:** 2026-02-22T03:40:44Z
- **Completed:** 2026-02-22T03:47:48Z
- **Tasks:** 2
- **Files modified:** 18

## Accomplishments
- Extracted 6 data pipeline services as independently-importable FastAPI sub-applications under `services/`
- S3 config imports (MINIO_BUCKET, get_s3_config, get_s3_presign_config) rewired from api.config to core.config for episodes and uploads
- Station auth imports rewired from api.middleware.station_auth to core.station_auth for stations and sync services
- WebSocket endpoint for real-time station updates included in stations service using core.database.async_session_factory
- Sync service inline Pydantic schemas preserved in routes.py (service-local, not shared)

## Task Commits

Each task was committed atomically:

1. **Task 1: Extract stations, tasks, and trials services** - `a39fd9c` (feat) -- pre-existing commit
2. **Task 2: Extract episodes, sync, and uploads services** - `61b2b7c` (feat)

## Files Created/Modified
- `teleop-manager/backend/services/stations/{__init__,app,routes}.py` - Stations service: CRUD, TOFU registration, heartbeat, events, key rotation, WebSocket
- `teleop-manager/backend/services/tasks/{__init__,app,routes}.py` - Tasks service: CRUD, dataset aggregation, QC distribution, reviewer management, worker endpoints
- `teleop-manager/backend/services/trials/{__init__,app,routes}.py` - Trials service: CRUD with eval criteria auto-derivation
- `teleop-manager/backend/services/episodes/{__init__,app,routes}.py` - Episodes service: CRUD, state machine, S3 presigning for camera videos
- `teleop-manager/backend/services/sync/{__init__,app,routes}.py` - Sync service: batch push with inline schemas, station auth, rate limiting
- `teleop-manager/backend/services/uploads/{__init__,app,routes}.py` - Uploads service: CRUD, state machine, retry logic, S3 presigning, file listing

## Decisions Made
- Episodes and uploads import S3 config from `core.config` (not `api.config`) -- both modules export the same helpers
- Sync service inline Pydantic schemas (SyncOperation, SyncPushRequest, SyncOperationError, SyncPushResponse) kept in `services/sync/routes.py` as they are service-local
- WebSocket endpoint included in stations service at `/ws` path, using `core.database.async_session_factory` for DB sessions
- Empty path routes use `"/"` per Plan 01 convention (avoids FastAPI 'Prefix and path cannot be both empty' error)

## Deviations from Plan

None - plan executed exactly as written. Task 1 services (stations, tasks, trials) had been partially committed by a prior execution (`a39fd9c`); content verified identical and Task 2 services (episodes, sync, uploads) created fresh.

## Issues Encountered
None.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- 11 of 17 services now extracted (5 foundation + 6 data pipeline)
- Ready for 04-03: Extract analytics/intelligence services (collections, qc, annotations, assignments, ensemble, dashboard)
- All established patterns (service template, import rewiring, S3 config from core) validated

## Self-Check: PASSED

All 18 created files verified present. Both task commits (a39fd9c, 61b2b7c) verified in git history.

---
*Phase: 04-service-extraction*
*Completed: 2026-02-22*
